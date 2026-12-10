"""
- Verifies the seeding implementation against real PostgreSQL.
- Ensures that repeatedly running the seed operation does not introduce duplicates or overwrite existing records.
"""

from uuid import uuid4

import pytest
from sqlalchemy import select, text

from crispit.db.seed import BUILTIN_SUMMARY_MODES, seed_summary_modes
from crispit.db.session import SessionLocal, engine
from crispit.models import SummaryMode, User


@pytest.mark.integration
def test_seed_summary_modes() -> None:
    url = engine.url
    assert url.drivername == "postgresql+psycopg"
    assert url.host in {"localhost", "127.0.0.1", "::1"}
    assert url.port == 5433
    assert url.database == "crispit_test"
    assert not url.query

    expected = {
        "crisp": "Crisp Summary",
        "medium": "Medium Summary",
        "detailed": "Detailed Notes",
    }
    prompts = {key: prompt for key, _, prompt in BUILTIN_SUMMARY_MODES}
    builtin_modes = select(SummaryMode).where(
        SummaryMode.is_builtin.is_(True), SummaryMode.mode_key.in_(expected)
    )

    # Closing the session rolls back every change, even if an assertion fails.
    with SessionLocal() as session:
        assert session.scalar(text("SELECT current_database()")) == "crispit_test"

        # Free the approved keys within this transaction if the test database was already seeded.
        for existing in session.scalars(builtin_modes):
            existing.mode_key = f"test_seed_{uuid4().hex}"

        owner = User()
        session.add(owner)
        session.flush()
        owner_id = owner.id
        custom = SummaryMode(
            owner_user_id=owner_id,
            mode_key="crisp",
            name="Custom Crisp",
            prompt_template="A user's own prompt.",
            is_builtin=False,
            is_enabled=False,
        )
        session.add(custom)
        session.flush()
        custom_id = custom.id

        assert seed_summary_modes(session) == 3
        inserted = session.scalars(builtin_modes).all()
        assert len(inserted) == 3
        assert {mode.mode_key: mode.name for mode in inserted} == expected
        for mode in inserted:
            assert mode.prompt_template == prompts[mode.mode_key]
            assert mode.owner_user_id is None
            assert mode.is_builtin is True
            assert mode.is_enabled is True

        crisp = next(mode for mode in inserted if mode.mode_key == "crisp")
        crisp_id = crisp.id
        crisp.name = "Edited Crisp"
        crisp.prompt_template = "An edited built-in prompt."
        crisp.is_enabled = False
        session.flush()

        assert seed_summary_modes(session) == 0
        session.expire_all()
        assert {mode.id for mode in session.scalars(builtin_modes)} == {
            mode.id for mode in inserted
        }
        saved_crisp = session.get(SummaryMode, crisp_id)
        assert saved_crisp is not None
        assert saved_crisp.name == "Edited Crisp"
        assert saved_crisp.prompt_template == "An edited built-in prompt."
        assert saved_crisp.is_enabled is False

        saved_custom = session.get(SummaryMode, custom_id)
        assert saved_custom is not None
        assert saved_custom.owner_user_id == owner_id
        assert saved_custom.mode_key == "crisp"
        assert saved_custom.name == "Custom Crisp"
        assert saved_custom.prompt_template == "A user's own prompt."
        assert saved_custom.is_builtin is False
        assert saved_custom.is_enabled is False
