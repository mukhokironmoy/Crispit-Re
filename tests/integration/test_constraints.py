from dataclasses import dataclass
from datetime import time
from uuid import uuid4

import pytest
from psycopg import Error
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql import Executable

from crispit.db.base import Base
from crispit.models import (
    Delivery,
    DeliveryAttempt,
    DeliveryItem,
    DeliveryPreference,
    ProcessingJob,
    Source,
    SourceSubscription,
    Summary,
    SummaryMode,
    TelegramIdentity,
    User,
    Video,
)

pytestmark = pytest.mark.integration


def assert_violation(
    session: Session, statement: Executable, sqlstate: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError) as error, session.begin_nested():
        session.execute(statement)
    original = error.value.orig
    assert isinstance(original, Error)
    assert original.sqlstate == sqlstate
    assert original.diag.constraint_name == constraint


@dataclass
class DeliveryRecords:
    user: User
    delivery: Delivery
    first: Summary
    second: Summary


@pytest.fixture
def delivery_records(pg_session: Session) -> DeliveryRecords:
    user = User()
    source = Source(youtube_channel_id=uuid4().hex, title="Test channel")
    video = Video(source=source, youtube_video_id=uuid4().hex, title="Test video")
    mode = SummaryMode(
        mode_key=uuid4().hex, name="Test mode", prompt_template="Summarise.", is_builtin=True
    )
    first, second = [
        Summary(
            processing_job=ProcessingJob(video=video, summary_mode=mode, requested_by_user=user),
            video=video,
            summary_mode=mode,
            content={},
            provider="test",
            model_name="test-model",
        )
        for _ in range(2)
    ]
    delivery = Delivery(
        user=user, delivery_key=uuid4().hex, delivery_policy="immediate", output_format="text"
    )
    pg_session.add_all([first, second, delivery])
    pg_session.flush()
    return DeliveryRecords(user, delivery, first, second)


def test_identity_and_source_uniqueness(pg_session: Session) -> None:
    user = User()
    other_user = User()
    source = Source(youtube_channel_id=uuid4().hex, title="Test channel")
    identity = TelegramIdentity(user=user, telegram_user_id=uuid4().int >> 65)
    subscription = SourceSubscription(user=user, source=source)
    pg_session.add_all([identity, subscription, other_user])
    pg_session.flush()

    assert_violation(
        pg_session,
        insert(TelegramIdentity).values(
            user_id=other_user.id, telegram_user_id=identity.telegram_user_id
        ),
        "23505",
        "uq_telegram_identities_telegram_user_id",
    )
    assert_violation(
        pg_session,
        insert(Source).values(youtube_channel_id=source.youtube_channel_id, title="Duplicate"),
        "23505",
        "uq_sources_youtube_channel_id",
    )
    assert_violation(
        pg_session,
        insert(SourceSubscription).values(user_id=user.id, source_id=source.id),
        "23505",
        "uq_source_subscriptions_user_source",
    )
    pg_session.execute(
        insert(SourceSubscription).values(user_id=other_user.id, source_id=source.id)
    )
    assert set(
        pg_session.scalars(
            select(SourceSubscription.user_id).where(SourceSubscription.source_id == source.id)
        )
    ) == {user.id, other_user.id}


def test_summary_mode_key_uniqueness_is_scoped_by_owner(pg_session: Session) -> None:
    first_owner, second_owner = User(), User()
    pg_session.add_all([first_owner, second_owner])
    pg_session.flush()
    mode = insert(SummaryMode).values(
        mode_key=uuid4().hex, name="Shared key", prompt_template="Summarise."
    )
    builtin = mode.values(is_builtin=True)
    custom = mode.values(is_builtin=False, owner_user_id=first_owner.id)
    pg_session.execute(builtin)
    pg_session.execute(custom)
    assert_violation(pg_session, builtin, "23505", "uq_summary_modes_builtin_key")
    assert_violation(pg_session, custom, "23505", "uq_summary_modes_owner_key")
    pg_session.execute(custom.values(owner_user_id=second_owner.id))


def test_delivery_preference_and_delivery_key_uniqueness(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    preference = insert(DeliveryPreference).values(user_id=delivery_records.user.id)
    pg_session.execute(preference)
    assert_violation(pg_session, preference, "23505", "uq_delivery_preferences_user_id")
    delivery = delivery_records.delivery
    assert_violation(
        pg_session,
        insert(Delivery).values(
            user_id=delivery.user_id,
            delivery_key=delivery.delivery_key,
            delivery_policy="immediate",
            output_format="text",
        ),
        "23505",
        "uq_deliveries_delivery_key",
    )


def test_one_summary_per_processing_job(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    first = delivery_records.first
    assert_violation(
        pg_session,
        insert(Summary).values(
            processing_job_id=first.processing_job_id,
            video_id=first.video_id,
            summary_mode_id=first.summary_mode_id,
            content={},
            provider="test",
            model_name="test-model",
        ),
        "23505",
        "uq_summaries_processing_job_id",
    )


def test_delivery_items_and_attempt_numbers_are_unique_within_delivery(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    delivery_id = delivery_records.delivery.id
    item = insert(DeliveryItem).values(
        delivery_id=delivery_id, summary_id=delivery_records.first.id, position=1
    )
    attempt = insert(DeliveryAttempt).values(delivery_id=delivery_id, attempt_number=1)
    pg_session.execute(item)
    pg_session.execute(attempt)
    assert_violation(
        pg_session,
        item.values(summary_id=delivery_records.second.id),
        "23505",
        "uq_delivery_items_delivery_position",
    )
    assert_violation(
        pg_session, item.values(position=2), "23505", "uq_delivery_items_delivery_summary"
    )
    assert_violation(pg_session, attempt, "23505", "uq_delivery_attempts_delivery_number")

    other_delivery_id = pg_session.execute(
        insert(Delivery)
        .values(
            user_id=delivery_records.user.id,
            delivery_key=uuid4().hex,
            delivery_policy="immediate",
            output_format="text",
        )
        .returning(Delivery.id)
    ).scalar_one()
    pg_session.execute(item.values(delivery_id=other_delivery_id))
    pg_session.execute(attempt.values(delivery_id=other_delivery_id))


@pytest.mark.parametrize("is_builtin", [True, False], ids=["owned-builtin", "ownerless-custom"])
def test_summary_mode_ownership_check(pg_session: Session, is_builtin: bool) -> None:
    owner = User()
    pg_session.add(owner)
    pg_session.flush()
    assert_violation(
        pg_session,
        insert(SummaryMode).values(
            mode_key=uuid4().hex,
            name="Invalid mode",
            prompt_template="Summarise.",
            is_builtin=is_builtin,
            owner_user_id=owner.id if is_builtin else None,
        ),
        "23514",
        "ck_summary_modes_ownership",
    )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        pytest.param({"status": "invalid"}, "ck_processing_jobs_status", id="status"),
        pytest.param({"attempt_count": -1}, "ck_processing_jobs_attempts", id="negative-count"),
        pytest.param({"max_attempts": 0}, "ck_processing_jobs_attempts", id="zero-limit"),
        pytest.param({"attempt_count": 4}, "ck_processing_jobs_attempts", id="above-limit"),
    ],
)
def test_processing_job_checks(
    pg_session: Session,
    delivery_records: DeliveryRecords,
    values: dict[str, str | int],
    constraint: str,
) -> None:
    assert_violation(
        pg_session,
        update(ProcessingJob)
        .where(ProcessingJob.id == delivery_records.first.processing_job_id)
        .values(**values),
        "23514",
        constraint,
    )


@pytest.mark.parametrize(
    ("policy", "delivery_time"),
    [
        pytest.param("daily", None, id="daily-without-time"),
        pytest.param("immediate", time(9), id="immediate-with-time"),
    ],
)
def test_delivery_preference_policy_time_check(
    pg_session: Session, policy: str, delivery_time: time | None
) -> None:
    user = User()
    pg_session.add(user)
    pg_session.flush()
    assert_violation(
        pg_session,
        insert(DeliveryPreference).values(
            user_id=user.id, delivery_policy=policy, delivery_time=delivery_time
        ),
        "23514",
        "ck_delivery_preferences_time",
    )


def test_summary_schema_version_check(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    assert_violation(
        pg_session,
        update(Summary).where(Summary.id == delivery_records.first.id).values(schema_version=0),
        "23514",
        "ck_summaries_schema_version",
    )


def test_delivery_status_and_number_checks(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    delivery_id = delivery_records.delivery.id
    assert_violation(
        pg_session,
        update(Delivery).where(Delivery.id == delivery_id).values(status="invalid"),
        "23514",
        "ck_deliveries_status",
    )
    assert_violation(
        pg_session,
        insert(DeliveryItem).values(
            delivery_id=delivery_id, summary_id=delivery_records.first.id, position=0
        ),
        "23514",
        "ck_delivery_items_position",
    )
    assert_violation(
        pg_session,
        insert(DeliveryAttempt).values(delivery_id=delivery_id, attempt_number=0),
        "23514",
        "ck_delivery_attempts_attempt_number",
    )


def test_foreign_key_rejects_missing_user(pg_session: Session) -> None:
    assert_violation(
        pg_session,
        insert(TelegramIdentity).values(user_id=uuid4(), telegram_user_id=uuid4().int >> 65),
        "23503",
        "telegram_identities_user_id_fkey",
    )


def test_delete_delivery_cascades_to_items_only(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    delivery_id, summary_id = delivery_records.delivery.id, delivery_records.first.id
    item_id = pg_session.execute(
        insert(DeliveryItem)
        .values(delivery_id=delivery_id, summary_id=summary_id, position=1)
        .returning(DeliveryItem.id)
    ).scalar_one()
    deleted_id = pg_session.execute(
        delete(Base.metadata.tables["deliveries"])
        .where(Delivery.id == delivery_id)
        .returning(Delivery.id)
    ).scalar_one()
    assert deleted_id == delivery_id
    assert pg_session.scalar(select(Delivery.id).where(Delivery.id == delivery_id)) is None
    assert pg_session.scalar(select(DeliveryItem.id).where(DeliveryItem.id == item_id)) is None
    assert pg_session.scalar(select(Summary.id).where(Summary.id == summary_id)) == summary_id


def test_delete_delivery_with_attempt_is_restricted(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    delivery_id = delivery_records.delivery.id
    pg_session.execute(insert(DeliveryAttempt).values(delivery_id=delivery_id, attempt_number=1))
    assert_violation(
        pg_session,
        delete(Base.metadata.tables["deliveries"]).where(Delivery.id == delivery_id),
        "23503",
        "delivery_attempts_delivery_id_fkey",
    )
    assert pg_session.scalar(select(Delivery.id).where(Delivery.id == delivery_id)) == delivery_id


def test_delete_requesting_user_sets_job_reference_to_null(
    pg_session: Session, delivery_records: DeliveryRecords
) -> None:
    requester = User()
    pg_session.add(requester)
    pg_session.flush()
    requester_id = requester.id
    job_id = delivery_records.first.processing_job_id
    saved_requester_id = pg_session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job_id)
        .values(requested_by_user_id=requester_id)
        .returning(ProcessingJob.requested_by_user_id)
    ).scalar_one()
    assert saved_requester_id == requester_id
    deleted_id = pg_session.execute(
        delete(Base.metadata.tables["users"]).where(User.id == requester_id).returning(User.id)
    ).scalar_one()
    assert deleted_id == requester_id
    assert pg_session.scalar(select(User.id).where(User.id == requester_id)) is None
    assert (
        pg_session.execute(
            select(ProcessingJob.requested_by_user_id).where(ProcessingJob.id == job_id)
        ).scalar_one()
        is None
    )
