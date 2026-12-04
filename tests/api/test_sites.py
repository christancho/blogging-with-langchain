import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from api.auth import hash_password
from api.models import Job, Settings, Site
from api.site_crypto import decrypt_secret
from tests.api.conftest import TEST_GHOST_KEY, add_site

NEW_KEY = "aaaa1111:" + "cd" * 32


@pytest_asyncio.fixture
async def seeded_settings(db):
    if not (await db.execute(select(Settings))).scalar_one_or_none():
        db.add(Settings(password_hash=hash_password("testpass")))
        await db.commit()


def _body(**over):
    return {"slug": "boralio", "name": "Boralio", "ghost_api_url": "https://cms.boralio.test",
            "ghost_admin_key": TEST_GHOST_KEY, "ghost_author_id": None, **over}


async def test_sites_require_auth(client):
    assert (await client.get("/sites")).status_code == 401


async def test_create_first_site_becomes_default_and_hides_key(authed_client, db, seeded_settings):
    resp = await authed_client.post("/sites", json=_body())
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["slug"] == "boralio" and data["is_default"] is True and data["enabled"] is True
    assert data["has_key"] is True
    assert TEST_GHOST_KEY not in resp.text and "ghost_admin_key" not in data
    site = (await db.execute(select(Site))).scalar_one()
    assert decrypt_secret(site.ghost_admin_key_enc) == TEST_GHOST_KEY


async def test_second_site_is_not_default(authed_client, db, seeded_settings):
    await add_site(db, "christianmendieta")
    data = (await authed_client.post("/sites", json=_body())).json()
    assert data["is_default"] is False


async def test_list_sites_never_returns_keys(authed_client, db, seeded_settings):
    await add_site(db, "christianmendieta")
    resp = await authed_client.get("/sites")
    assert resp.status_code == 200
    assert [s["slug"] for s in resp.json()] == ["christianmendieta"]
    assert TEST_GHOST_KEY not in resp.text and "enc" not in resp.text


@pytest.mark.parametrize("over", [
    {"slug": "Bad Slug"},
    {"ghost_api_url": "cms.boralio.test"},
    {"ghost_admin_key": "not-a-key"},
    {"name": "   "},
])
async def test_create_site_validates_input(authed_client, seeded_settings, over):
    assert (await authed_client.post("/sites", json=_body(**over))).status_code == 422


async def test_duplicate_slug_conflicts(authed_client, db, seeded_settings):
    await add_site(db, "boralio")
    assert (await authed_client.post("/sites", json=_body())).status_code == 409


async def test_update_without_key_keeps_it(authed_client, db, seeded_settings):
    site = await add_site(db, "boralio")
    resp = await authed_client.put(f"/sites/{site.id}", json={"name": "Boralio AI", "ghost_admin_key": ""})
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "Boralio AI"
    await db.refresh(site)
    assert decrypt_secret(site.ghost_admin_key_enc) == TEST_GHOST_KEY


async def test_update_with_new_key_replaces_it(authed_client, db, seeded_settings):
    site = await add_site(db, "boralio")
    resp = await authed_client.put(f"/sites/{site.id}", json={"ghost_admin_key": NEW_KEY})
    assert resp.status_code == 200
    assert NEW_KEY not in resp.text
    await db.refresh(site)
    assert decrypt_secret(site.ghost_admin_key_enc) == NEW_KEY


async def test_make_default_moves_the_flag(authed_client, db, seeded_settings):
    first = await add_site(db, "christianmendieta")
    second = await add_site(db, "boralio", is_default=False)
    resp = await authed_client.put(f"/sites/{second.id}", json={"is_default": True})
    assert resp.status_code == 200 and resp.json()["is_default"] is True
    await db.refresh(first)
    assert first.is_default is False


async def test_default_site_cannot_be_disabled(authed_client, db, seeded_settings):
    site = await add_site(db, "christianmendieta")
    assert (await authed_client.put(f"/sites/{site.id}", json={"enabled": False})).status_code == 409


async def test_disabled_site_cannot_become_default(authed_client, db, seeded_settings):
    await add_site(db, "christianmendieta")
    off = await add_site(db, "old", is_default=False, enabled=False)
    assert (await authed_client.put(f"/sites/{off.id}", json={"is_default": True})).status_code == 409


async def test_update_unknown_site_404(authed_client, seeded_settings):
    assert (await authed_client.put("/sites/9999", json={"name": "x"})).status_code == 404


async def test_delete_site_without_jobs(authed_client, db, seeded_settings):
    await add_site(db, "christianmendieta")
    site = await add_site(db, "boralio", is_default=False)
    assert (await authed_client.delete(f"/sites/{site.id}")).status_code == 204
    assert [s["slug"] for s in (await authed_client.get("/sites")).json()] == ["christianmendieta"]


async def test_site_with_jobs_cannot_be_deleted(authed_client, db, seeded_settings):
    await add_site(db, "christianmendieta")
    site = await add_site(db, "boralio", is_default=False)
    db.add(Job(topic="t", tone="t", word_count=1, status="pending", site_id=site.id))
    await db.commit()
    resp = await authed_client.delete(f"/sites/{site.id}")
    assert resp.status_code == 409
    assert "disable" in resp.json()["detail"].lower()


async def test_default_site_cannot_be_deleted(authed_client, db, seeded_settings):
    site = await add_site(db, "christianmendieta")
    assert (await authed_client.delete(f"/sites/{site.id}")).status_code == 409


async def test_test_connection_ok(authed_client, db, seeded_settings, monkeypatch):
    site = await add_site(db, "boralio", url="https://cms.boralio.test")
    seen = {}

    async def fake_fetch(url, key):
        seen.update(url=url, key=key)
        return {"title": "Boralio"}
    monkeypatch.setattr("api.routes.sites.fetch_ghost_site", fake_fetch)
    resp = await authed_client.post(f"/sites/{site.id}/test")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "site_title": "Boralio"}
    assert seen == {"url": "https://cms.boralio.test", "key": TEST_GHOST_KEY}


async def test_test_connection_reports_failure(authed_client, db, seeded_settings, monkeypatch):
    site = await add_site(db, "boralio")

    async def fake_fetch(url, key):
        raise RuntimeError("Ghost answered 401")
    monkeypatch.setattr("api.routes.sites.fetch_ghost_site", fake_fetch)
    resp = await authed_client.post(f"/sites/{site.id}/test")
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "error": "Ghost answered 401"}


async def test_fetch_ghost_site_calls_admin_site_endpoint():
    from api.ghost_admin import fetch_ghost_site
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"site": {"title": "Boralio"}})

    out = await fetch_ghost_site("https://cms.boralio.test/", TEST_GHOST_KEY, transport=httpx.MockTransport(handler))
    assert out == {"title": "Boralio"}
    assert seen["url"] == "https://cms.boralio.test/ghost/api/admin/site/"
    assert seen["auth"].startswith("Ghost ")


async def test_fetch_ghost_site_raises_on_http_error():
    from api.ghost_admin import fetch_ghost_site
    transport = httpx.MockTransport(lambda r: httpx.Response(401, text="Unauthorized"))
    with pytest.raises(RuntimeError, match="401"):
        await fetch_ghost_site("https://cms.boralio.test", TEST_GHOST_KEY, transport=transport)


async def test_mcp_list_sites_shows_enabled_sites_without_keys(test_engine):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from api.mcp_server import list_sites_impl
    sf = async_sessionmaker(test_engine, expire_on_commit=False)
    async with sf() as db:
        await add_site(db, "christianmendieta")
        await add_site(db, "old", is_default=False, enabled=False)
    out = await list_sites_impl(sf)
    assert out == [{"slug": "christianmendieta", "name": "christianmendieta.test",
                    "url": "https://christianmendieta.test", "is_default": True}]


async def test_startup_check_passes_without_sites_or_with_the_right_key(db, monkeypatch):
    from api.sites import check_sites_key
    monkeypatch.delenv("SITES_ENCRYPTION_KEY")
    await check_sites_key(db)  # no sites yet: the key isn't needed
    monkeypatch.undo()
    await add_site(db, "christianmendieta")
    await check_sites_key(db)


@pytest.mark.parametrize("bad_key", [None, "fresh"])
async def test_startup_check_fails_when_sites_exist_and_key_is_missing_or_wrong(db, monkeypatch, bad_key):
    from cryptography.fernet import Fernet
    from api.sites import check_sites_key
    from api.site_crypto import SiteKeyError
    await add_site(db, "christianmendieta")
    if bad_key is None:
        monkeypatch.delenv("SITES_ENCRYPTION_KEY")
    else:
        monkeypatch.setenv("SITES_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(SiteKeyError, match="SITES_ENCRYPTION_KEY"):
        await check_sites_key(db)


async def test_first_site_must_be_enabled(authed_client, seeded_settings):
    resp = await authed_client.post("/sites", json=_body(enabled=False))
    assert resp.status_code == 409


async def test_changing_url_requires_reentering_the_key(authed_client, db, seeded_settings):
    """Otherwise the stored key could be used to sign a token sent to an arbitrary URL."""
    site = await add_site(db, "boralio")
    resp = await authed_client.put(f"/sites/{site.id}", json={"ghost_api_url": "https://evil.test"})
    assert resp.status_code == 422
    assert "key" in resp.json()["detail"].lower()
    resp = await authed_client.put(f"/sites/{site.id}", json={"ghost_api_url": "https://new.test", "ghost_admin_key": NEW_KEY})
    assert resp.status_code == 200
    # Same URL resent without a key is fine (the edit form always sends the URL).
    resp = await authed_client.put(f"/sites/{site.id}", json={"ghost_api_url": "https://new.test", "name": "N"})
    assert resp.status_code == 200


async def test_first_site_adopts_jobs_without_a_site(authed_client, db, seeded_settings):
    job = Job(topic="old", tone="t", word_count=1, status="completed")
    db.add(job)
    await db.commit()
    resp = await authed_client.post("/sites", json=_body())
    assert resp.status_code == 201
    await db.refresh(job)
    assert job.site_id == resp.json()["id"]


async def test_resolve_site_ignores_a_disabled_default(db):
    from api.sites import resolve_site
    await add_site(db, "christianmendieta", enabled=False)
    assert await resolve_site(db, None) is None
