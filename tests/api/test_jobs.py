import pytest
import pytest_asyncio
import uuid
from sqlalchemy import select
from api.auth import hash_password
from api.models import Settings, Job


@pytest_asyncio.fixture
async def seeded_settings(db):
    result = await db.execute(select(Settings))
    existing = result.scalar_one_or_none()
    if existing:
        return existing
    s = Settings(password_hash=hash_password("testpass"))
    db.add(s)
    await db.commit()
    return s


async def test_create_job(authed_client, seeded_settings):
    resp = await authed_client.post("/jobs", json={"topic": "AI in healthcare", "tone": "informative", "word_count": 3500})
    assert resp.status_code == 201
    data = resp.json()
    assert data["topic"] == "AI in healthcare"
    assert data["status"] == "pending"
    assert "id" in data


async def test_list_jobs(authed_client, seeded_settings):
    await authed_client.post("/jobs", json={"topic": "Topic A", "tone": "casual", "word_count": 2000})
    await authed_client.post("/jobs", json={"topic": "Topic B", "tone": "technical", "word_count": 4000})
    resp = await authed_client.get("/jobs")
    assert resp.status_code == 200
    jobs = resp.json()
    assert len(jobs) >= 2
    assert jobs[0]["created_at"] >= jobs[1]["created_at"]


async def test_get_job(authed_client, seeded_settings):
    create_resp = await authed_client.post("/jobs", json={"topic": "Get test", "tone": "informative", "word_count": 3500})
    job_id = create_resp.json()["id"]
    resp = await authed_client.get(f"/jobs/{job_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == job_id


async def test_get_job_not_found(authed_client, seeded_settings):
    resp = await authed_client.get(f"/jobs/{uuid.uuid4()}")
    assert resp.status_code == 404


async def test_delete_pending_job(authed_client, seeded_settings):
    create_resp = await authed_client.post("/jobs", json={"topic": "Delete me", "tone": "informative", "word_count": 3500})
    job_id = create_resp.json()["id"]
    resp = await authed_client.delete(f"/jobs/{job_id}")
    assert resp.status_code == 204
    get_resp = await authed_client.get(f"/jobs/{job_id}")
    assert get_resp.status_code == 404


async def test_delete_non_pending_job_fails(authed_client, db, seeded_settings):
    job = Job(topic="Running job", tone="informative", word_count=3500, status="running")
    db.add(job)
    await db.commit()
    resp = await authed_client.delete(f"/jobs/{job.id}")
    assert resp.status_code == 409


async def test_retry_failed_job(authed_client, db, seeded_settings):
    job = Job(topic="Failed job", tone="informative", word_count=3500, status="failed", error="timeout")
    db.add(job)
    await db.commit()
    resp = await authed_client.post(f"/jobs/{job.id}/retry")
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["topic"] == "Failed job"


async def test_retry_non_failed_job_fails(authed_client, db, seeded_settings):
    job = Job(topic="Pending job", tone="informative", word_count=3500, status="pending")
    db.add(job)
    await db.commit()
    resp = await authed_client.post(f"/jobs/{job.id}/retry")
    assert resp.status_code == 409


async def test_unauthenticated_requests_rejected(client):
    resp = await client.get("/jobs")
    assert resp.status_code == 401


async def test_create_job_with_session_notes(authed_client, seeded_settings):
    resp = await authed_client.post("/jobs", json={"topic": "T", "session_notes": "steps ${X}"})
    assert resp.status_code == 201
    assert resp.json()["session_notes"] == "steps ${X}"


async def test_retry_job_copies_session_notes(authed_client, db, seeded_settings):
    job = Job(topic="F", tone="informative", word_count=3500, status="failed",
              error="timeout", session_notes="notes")
    db.add(job)
    await db.commit()
    resp = await authed_client.post(f"/jobs/{job.id}/retry")
    assert resp.status_code == 201
    assert resp.json()["session_notes"] == "notes"


async def test_publish_job_uses_the_jobs_site(authed_client, db, seeded_settings, monkeypatch):
    from tests.api.conftest import add_site, TEST_GHOST_KEY
    site = await add_site(db, "boralio", url="https://cms.boralio.test")
    job = Job(topic="P", tone="t", word_count=100, status="completed", result={"final_content": "# T"}, site_id=site.id)
    db.add(job)
    await db.commit()

    seen = {}

    def fake_publisher(state, config=None):
        seen.update(config["configurable"]["ghost"])
        return {"publication_status": "published", "ghost_post_url": "https://cms.boralio.test/p", "ghost_post_id": "i"}
    monkeypatch.setattr("agentic.nodes.publisher.publisher_node", fake_publisher)

    resp = await authed_client.post(f"/jobs/{job.id}/publish")
    assert resp.status_code == 200, resp.text
    assert resp.json()["url"] == "https://cms.boralio.test/p"
    assert seen == {"api_url": "https://cms.boralio.test", "api_key": TEST_GHOST_KEY, "author_id": "author-1"}


async def test_create_job_defaults_to_default_site(authed_client, db, seeded_settings):
    from tests.api.conftest import add_site
    site = await add_site(db, "christianmendieta")
    await add_site(db, "boralio", is_default=False)
    resp = await authed_client.post("/jobs", json={"topic": "T"})
    assert resp.status_code == 201
    assert resp.json()["site"] == {"slug": "christianmendieta", "name": "christianmendieta.test"}
    job = await db.get(Job, uuid.UUID(resp.json()["id"]))
    assert job.site_id == site.id


async def test_create_job_with_site_slug(authed_client, db, seeded_settings):
    from tests.api.conftest import add_site
    await add_site(db, "christianmendieta")
    await add_site(db, "boralio", is_default=False)
    resp = await authed_client.post("/jobs", json={"topic": "T", "site": "boralio"})
    assert resp.status_code == 201
    assert resp.json()["site"]["slug"] == "boralio"


async def test_create_job_unknown_or_disabled_site_rejected(authed_client, db, seeded_settings):
    from tests.api.conftest import add_site
    await add_site(db, "christianmendieta")
    await add_site(db, "old", is_default=False, enabled=False)
    for slug in ("nope", "old"):
        resp = await authed_client.post("/jobs", json={"topic": "T", "site": slug})
        assert resp.status_code == 422
        assert slug in resp.json()["detail"]


async def test_create_job_without_any_site_has_no_site(authed_client, seeded_settings):
    resp = await authed_client.post("/jobs", json={"topic": "T"})
    assert resp.status_code == 201
    assert resp.json()["site"] is None


async def test_retry_keeps_site(authed_client, db, seeded_settings):
    from tests.api.conftest import add_site
    await add_site(db, "christianmendieta")
    site = await add_site(db, "boralio", is_default=False)
    job = Job(topic="F", tone="t", word_count=100, status="failed", site_id=site.id)
    db.add(job)
    await db.commit()
    resp = await authed_client.post(f"/jobs/{job.id}/retry")
    assert resp.status_code == 201
    assert resp.json()["site"]["slug"] == "boralio"


async def test_list_jobs_shows_site(authed_client, db, seeded_settings):
    from tests.api.conftest import add_site
    site = await add_site(db, "boralio")
    db.add(Job(topic="S", tone="t", word_count=100, status="pending", site_id=site.id))
    await db.commit()
    resp = await authed_client.get("/jobs")
    assert resp.json()[0]["site"]["slug"] == "boralio"
