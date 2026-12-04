"""add sites table and jobs.site_id; seed the default site from GHOST_* env

Revision ID: f1a7c3e9b2d4
Revises: e4b8c2d1a9f3
Create Date: 2026-12-04

"""
import ipaddress
import os
import re
from typing import Sequence, Union
from urllib.parse import urlparse

from alembic import op
import sqlalchemy as sa

revision: str = 'f1a7c3e9b2d4'
down_revision: Union[str, None] = 'e4b8c2d1a9f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _slug_for(url: str) -> tuple[str, str]:
    """Derive (slug, name) from a Ghost URL: https://christianmendieta.ca -> christianmendieta.

    The slug always matches the API's slug rules (lowercase, digits, dashes, max 50);
    IP hosts or anything that slugifies to nothing become "default".
    """
    host = (urlparse(url).hostname or url).lower().removeprefix("www.")
    try:
        ipaddress.ip_address(host)
        return "default", host
    except ValueError:
        pass
    slug = re.sub(r"[^a-z0-9-]+", "-", host.split(".")[0]).strip("-")[:50].strip("-")
    return slug or "default", host


def upgrade() -> None:
    """Create sites, add jobs.site_id, seed one default site from env and backfill jobs."""
    op.create_table(
        'sites',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('slug', sa.String(50), nullable=False, unique=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('ghost_api_url', sa.Text(), nullable=False),
        sa.Column('ghost_admin_key_enc', sa.Text(), nullable=False),
        sa.Column('ghost_author_id', sa.Text(), nullable=True),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        'uq_sites_one_default', 'sites', ['is_default'], unique=True,
        postgresql_where=sa.text('is_default'),
    )
    op.add_column('jobs', sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id'), nullable=True))
    op.create_index('ix_jobs_site_id', 'jobs', ['site_id'])

    url = os.environ.get("GHOST_API_URL", "").strip()
    key = os.environ.get("GHOST_API_KEY", "").strip()
    if not (url and key):
        print("[migration] GHOST_API_URL/GHOST_API_KEY not set: no default site seeded")
        return

    # Fails with a clear SiteKeyError if SITES_ENCRYPTION_KEY is missing: the
    # existing site's key must never be stored in clear text.
    from api.site_crypto import encrypt_secret
    slug, name = _slug_for(url)
    bind = op.get_bind()
    site_id = bind.execute(
        sa.text(
            "INSERT INTO sites (slug, name, ghost_api_url, ghost_admin_key_enc, ghost_author_id, is_default, enabled) "
            "VALUES (:slug, :name, :url, :enc, :author, true, true) RETURNING id"
        ),
        {
            "slug": slug, "name": name, "url": url, "enc": encrypt_secret(key),
            "author": os.environ.get("GHOST_AUTHOR_ID", "").strip() or None,
        },
    ).scalar_one()
    bind.execute(sa.text("UPDATE jobs SET site_id = :id WHERE site_id IS NULL"), {"id": site_id})
    print(f"[migration] seeded default site '{slug}' ({url}) and backfilled jobs")


def downgrade() -> None:
    """Drop jobs.site_id and the sites table."""
    op.drop_index('ix_jobs_site_id', table_name='jobs')
    op.drop_column('jobs', 'site_id')
    op.drop_index('uq_sites_one_default', table_name='sites')
    op.drop_table('sites')
