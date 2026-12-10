from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from crispit.models import (
    Delivery,
    DeliveryAttempt,
    DeliveryItem,
    DeliveryPreference,
    Source,
    SourceSubscription,
    Summary,
    SummaryMode,
    TelegramIdentity,
    User,
    Video,
)

pytestmark = pytest.mark.integration


def test_identity_and_source_relationships(pg_session: Session) -> None:
    user = User()
    source = Source(youtube_channel_id=uuid4().hex, title="Test channel")
    identity = TelegramIdentity(user=user, telegram_user_id=uuid4().int >> 65)
    video = Video(source=source, youtube_video_id=uuid4().hex, title="Test video")
    subscription = SourceSubscription(user=user, source=source)
    pg_session.add_all([identity, video, subscription])
    pg_session.flush()
    user_id, source_id = user.id, source.id
    identity_id, video_id, subscription_id = identity.id, video.id, subscription.id
    telegram_user_id = identity.telegram_user_id
    pg_session.expunge_all()

    saved_user = pg_session.get(User, user_id)
    saved_source = pg_session.get(Source, source_id)
    assert saved_user is not None
    assert saved_source is not None
    assert saved_user.created_at is not None
    assert [entry.id for entry in saved_user.telegram_identities] == [identity_id]
    assert saved_user.telegram_identities[0].telegram_user_id == telegram_user_id
    assert saved_user.telegram_identities[0].user.id == user_id
    assert [entry.id for entry in saved_source.videos] == [video_id]
    assert saved_source.videos[0].source.id == source_id
    assert [entry.id for entry in saved_user.source_subscriptions] == [subscription_id]
    saved_subscription = saved_user.source_subscriptions[0]
    assert saved_subscription.source.id == source_id
    assert saved_subscription.user.id == user_id
    assert saved_subscription.is_active is True


def test_summary_and_delivery_round_trip(pg_session: Session) -> None:
    user = User()
    source = Source(youtube_channel_id=uuid4().hex, title="Test channel")
    video = Video(source=source, youtube_video_id=uuid4().hex, title="Test video")
    mode = SummaryMode(
        owner=user, mode_key=uuid4().hex, name="Test mode", prompt_template="Summarise."
    )
    preference = DeliveryPreference(user=user)
    pg_session.add_all([video, mode, preference])
    pg_session.flush()

    # Omit job defaults from the INSERT to exercise PostgreSQL rather than ORM defaults.
    job_ids = [
        pg_session.execute(
            text(
                "INSERT INTO processing_jobs (id, video_id, summary_mode_id, requested_by_user_id) "
                "VALUES (:id, :video_id, :mode_id, :user_id) RETURNING id"
            ),
            {"id": uuid4(), "video_id": video.id, "mode_id": mode.id, "user_id": user.id},
        ).scalar_one()
        for _ in range(2)
    ]
    content = {
        "title": "Test summary",
        "sections": [{"heading": "Findings", "points": ["First result", "Second result"]}],
        "metadata": {"count": 2, "reviewed": True, "note": None},
    }
    first = Summary(
        processing_job_id=job_ids[0],
        video=video,
        summary_mode=mode,
        schema_version=2,
        content=content,
        provider="test",
        model_name="test-model",
    )
    second = Summary(
        processing_job_id=job_ids[1],
        video=video,
        summary_mode=mode,
        content={"sections": []},
        provider="test",
        model_name="test-model",
    )
    delivery = Delivery(
        user=user, delivery_key=uuid4().hex, delivery_policy="daily", output_format="pdf"
    )
    pg_session.add_all(
        [
            DeliveryItem(delivery=delivery, summary=second, position=2),
            DeliveryItem(delivery=delivery, summary=first, position=1),
            DeliveryAttempt(delivery=delivery, attempt_number=2, status="sent"),
            DeliveryAttempt(delivery=delivery, attempt_number=1, status="failed"),
        ]
    )
    pg_session.flush()
    user_id, video_id, mode_id = user.id, video.id, mode.id
    delivery_id, first_id, second_id = delivery.id, first.id, second.id
    pg_session.expunge_all()

    saved_delivery = pg_session.get(Delivery, delivery_id)
    assert saved_delivery is not None
    assert saved_delivery.user.id == user_id
    assert saved_delivery.status == "pending"
    assert [(item.position, item.summary.id) for item in saved_delivery.items] == [
        (1, first_id),
        (2, second_id),
    ]
    assert all(item.delivery.id == delivery_id for item in saved_delivery.items)
    saved_first, saved_second = (item.summary for item in saved_delivery.items)
    assert saved_first.content == content
    assert saved_first.schema_version == 2
    assert saved_second.schema_version == 1
    assert all(summary.video.id == video_id for summary in (saved_first, saved_second))
    assert all(summary.summary_mode.id == mode_id for summary in (saved_first, saved_second))
    assert [saved_first.processing_job.id, saved_second.processing_job.id] == job_ids
    job = saved_first.processing_job
    assert job.video.id == video_id
    assert job.summary_mode.id == mode_id
    assert job.requested_by_user_id == user_id
    assert (job.status, job.attempt_count, job.max_attempts) == ("pending", 0, 3)
    assert job.available_at is not None
    assert job.claimed_at is None
    assert job.summary is saved_first
    assert saved_first.summary_mode.owner_user_id == user_id
    assert saved_first.summary_mode.is_enabled is True

    saved_preference = saved_delivery.user.delivery_preference
    assert saved_preference is not None
    assert saved_preference.user.id == user_id
    assert saved_preference.delivery_policy == "immediate"
    assert saved_preference.output_format == "text"
    assert saved_preference.timezone == "UTC"
    assert saved_preference.delivery_time is None
    assert [(attempt.attempt_number, attempt.status) for attempt in saved_delivery.attempts] == [
        (1, "failed"),
        (2, "sent"),
    ]
    assert all(attempt.delivery.id == delivery_id for attempt in saved_delivery.attempts)
