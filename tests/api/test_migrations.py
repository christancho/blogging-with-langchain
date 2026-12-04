import os
import subprocess
import sys
import uuid
import asyncpg
from api.pg_dsn import plain_dsn

DSN = plain_dsn(os.environ["DATABASE_URL"])
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


async def test_alembic_upgrade_head_on_fresh_database():
    """Run migrations exactly as the API container does on startup.

    The Dockerfile runs `alembic upgrade head` with the app's asyncpg
    DATABASE_URL before uvicorn starts; if it fails, the container never
    becomes healthy and the deploy rolls back. The rest of the suite builds
    the schema with create_all, so without this test a broken migration path
    (e.g. a driver change in a SQLAlchemy upgrade) goes unnoticed.
    """
    db_name = f"migr_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(DSN)
    await admin.execute(f'CREATE DATABASE "{db_name}"')
    try:
        base, _, _ = DSN.rpartition("/")
        env = {**os.environ, "DATABASE_URL": f"{base}/{db_name}".replace("postgresql://", "postgresql+asyncpg://", 1)}
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "--config", "api/alembic.ini", "upgrade", "head"],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]

        conn = await asyncpg.connect(f"{base}/{db_name}")
        try:
            tables = {r["tablename"] for r in await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
            trigger = await conn.fetchval("SELECT tgname FROM pg_trigger WHERE tgname = 'jobs_changed_notify'")
        finally:
            await conn.close()
        assert {"jobs", "settings", "sites", "alembic_version"} <= tables
        assert trigger == "jobs_changed_notify"
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
        await admin.close()


PRE_SITES_REVISION = "e4b8c2d1a9f3"
GHOST_ENV = {
    "GHOST_API_URL": "https://christianmendieta.ca",
    "GHOST_API_KEY": "6489abc:" + "ab" * 32,
    "GHOST_AUTHOR_ID": "author-1",
}


def _alembic(db_url: str, target: str, extra_env: dict) -> subprocess.CompletedProcess:
    """Run `alembic upgrade <target>` against db_url; GHOST_*/key come only from extra_env."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GHOST_") and k != "SITES_ENCRYPTION_KEY"}
    env.update({"DATABASE_URL": db_url, **extra_env})
    return subprocess.run(
        [sys.executable, "-m", "alembic", "--config", "api/alembic.ini", "upgrade", target],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )


async def _with_old_job(run):
    """Create a DB at the pre-sites revision holding one job, then call run(db_url, base)."""
    db_name = f"migr_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(DSN)
    await admin.execute(f'CREATE DATABASE "{db_name}"')
    base, _, _ = DSN.rpartition("/")
    db_url = f"{base}/{db_name}".replace("postgresql://", "postgresql+asyncpg://", 1)
    try:
        proc = _alembic(db_url, PRE_SITES_REVISION, {})
        assert proc.returncode == 0, proc.stderr[-2000:]
        conn = await asyncpg.connect(f"{base}/{db_name}")
        try:
            await conn.execute(
                "INSERT INTO jobs (id, topic, tone, word_count, status) VALUES ($1, 'old', 'warm', 100, 'completed')",
                uuid.uuid4(),
            )
        finally:
            await conn.close()
        await run(db_url, f"{base}/{db_name}")
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        await admin.close()


async def test_migration_seeds_default_site_from_env_and_backfills_jobs():
    from cryptography.fernet import Fernet
    key = Fernet.generate_key().decode()

    async def run(db_url, plain_url):
        proc = _alembic(db_url, "head", {**GHOST_ENV, "SITES_ENCRYPTION_KEY": key})
        assert proc.returncode == 0, proc.stderr[-2000:]
        conn = await asyncpg.connect(plain_url)
        try:
            sites = await conn.fetch("SELECT * FROM sites")
            orphans = await conn.fetchval("SELECT count(*) FROM jobs WHERE site_id IS NULL")
        finally:
            await conn.close()
        assert len(sites) == 1
        site = sites[0]
        assert site["slug"] == "christianmendieta"
        assert site["ghost_api_url"] == "https://christianmendieta.ca"
        assert site["ghost_author_id"] == "author-1"
        assert site["is_default"] is True and site["enabled"] is True
        assert GHOST_ENV["GHOST_API_KEY"] not in site["ghost_admin_key_enc"]
        assert Fernet(key.encode()).decrypt(site["ghost_admin_key_enc"].encode()).decode() == GHOST_ENV["GHOST_API_KEY"]
        assert orphans == 0

    await _with_old_job(run)


async def test_migration_without_ghost_env_seeds_nothing():
    async def run(db_url, plain_url):
        proc = _alembic(db_url, "head", {})
        assert proc.returncode == 0, proc.stderr[-2000:]
        conn = await asyncpg.connect(plain_url)
        try:
            assert await conn.fetchval("SELECT count(*) FROM sites") == 0
            assert await conn.fetchval("SELECT count(*) FROM jobs WHERE site_id IS NULL") == 1
        finally:
            await conn.close()

    await _with_old_job(run)


async def test_migration_with_ghost_env_but_no_encryption_key_fails_clearly():
    async def run(db_url, plain_url):
        proc = _alembic(db_url, "head", GHOST_ENV)
        assert proc.returncode != 0
        assert "SITES_ENCRYPTION_KEY" in proc.stderr

    await _with_old_job(run)


def _load_sites_migration():
    import importlib.util
    path = os.path.join(REPO_ROOT, "api/alembic/versions/f1a7c3e9b2d4_add_sites.py")
    spec = importlib.util.spec_from_file_location("sites_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_seed_slug_is_always_a_valid_slug():
    slug_for = _load_sites_migration()._slug_for
    assert slug_for("https://www.christianmendieta.ca") == ("christianmendieta", "christianmendieta.ca")
    assert slug_for("http://localhost:2368")[0] == "localhost"
    assert slug_for("https://" + "a" * 80 + ".com")[0] == "a" * 50
    assert slug_for("http://10.0.0.5:2368")[0] == "default"
