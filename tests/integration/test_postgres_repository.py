import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine

from db.repository import PostgresRepository
from db.tables import Base
from models import PipelineRun, RunStatus

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="Set TEST_DATABASE_URL to an isolated test database"
)


def test_pipeline_run_round_trips_through_postgres() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    repository = PostgresRepository(DATABASE_URL)
    run = PipelineRun(id=uuid4(), started_at=datetime.now(UTC), summary={"integration": True})
    try:
        Base.metadata.create_all(engine)
        repository.save_run(run)
        run.status = RunStatus.COMPLETED
        run.finished_at = datetime.now(UTC)
        repository.save_run(run)
    finally:
        repository.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
