import os
from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from crispit.core.config import Settings, get_settings

settings = Settings()

if settings.test_database_url is None:
    raise RuntimeError(
        "CRISPIT_TEST_DATABASE_URL must be set to run integration tests."
    )

os.environ["CRISPIT_DATABASE_URL"] = settings.test_database_url

get_settings.cache_clear()


@pytest.fixture
def pg_session() -> Iterator[Session]:
    """Check the migrated test target before opening a rollback-only session."""
    from crispit.db.session import SessionLocal, engine

    url = engine.url
    assert url.drivername == "postgresql+psycopg"
    assert url.host in {"localhost", "127.0.0.1", "::1"}
    assert url.port == 5433
    assert url.database == "crispit_test"
    assert not url.query

    with SessionLocal() as session:
        assert session.scalar(text("SELECT current_database()")) == "crispit_test"
        assert session.execute(
            text("SELECT version_num FROM public.alembic_version")
        ).scalars().all() == ["bfc77512b1de"]
        try:
            yield session
        finally:
            session.rollback()
