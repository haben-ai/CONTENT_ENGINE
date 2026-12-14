from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import Base, SessionLocal, engine, utcnow
from app.models import JobStatus, JobType, WorkflowJob
from app.services import jobs


def test_migrations_match_models(client):
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"Models changed without a migration: {diff}"


def test_job_retry_backoff_and_permanent_failure(client):
    calls = {"n": 0}

    def flaky(db, job, progress):
        calls["n"] += 1
        progress(50, "half")
        raise RuntimeError("boom")

    def permanent(db, job, progress):
        raise jobs.PermanentJobError("no point retrying")

    jobs.HANDLERS["flaky_test"] = flaky
    jobs.HANDLERS["perm_test"] = permanent
    with SessionLocal() as db:
        j = WorkflowJob(type="flaky_test", max_attempts=2, run_after=utcnow())
        p = WorkflowJob(type="perm_test", max_attempts=5, run_after=utcnow())
        db.add_all([j, p])
        db.commit()
        jid, pid = j.id, p.id
    jobs.run_pending()
    with SessionLocal() as db:
        j = db.get(WorkflowJob, jid)
        assert j.status == JobStatus.queued.value and j.attempts == 1 and j.run_after > utcnow()
        assert db.get(WorkflowJob, pid).status == JobStatus.failed.value
        assert db.get(WorkflowJob, pid).attempts == 1
        j.run_after = utcnow()
        db.commit()
    jobs.run_pending()
    with SessionLocal() as db:
        j = db.get(WorkflowJob, jid)
        assert j.status == JobStatus.failed.value and j.attempts == 2 and "boom" in j.error
        jobs.retry(db, j)
        assert j.status == JobStatus.queued.value and j.max_attempts == 3
        db.commit()
    assert calls["n"] == 2


def test_stale_running_jobs_are_recovered(client):
    with SessionLocal() as db:
        j = jobs.enqueue(db, JobType.collect_analytics, {"published_post_id": -1})
        j.status = JobStatus.running.value
        db.commit()
        assert jobs.recover_stale(db) >= 1
        db.refresh(j)
        assert j.status == JobStatus.queued.value
        jobs.cancel(j)
        db.commit()
