"""Site lookup and the Ghost credentials handed to the publisher."""
from sqlalchemy import select

from api.models import Site
from api.site_crypto import decrypt_secret


async def resolve_site(db, slug: str | None) -> Site | None:
    """Pick the site a new job publishes to.

    Args:
        db: An async SQLAlchemy session.
        slug: Requested site slug, or None for the default site.

    Returns:
        The Site, or None when no slug was given and no default site exists.

    Raises:
        ValueError: If the slug doesn't match an enabled site.
    """
    if slug is None:
        return (await db.execute(select(Site).where(Site.is_default, Site.enabled))).scalar_one_or_none()
    site = (await db.execute(select(Site).where(Site.slug == slug, Site.enabled))).scalar_one_or_none()
    if site is None:
        raise ValueError(f"Unknown or disabled site: {slug}")
    return site


def site_summary(site: Site | None) -> dict | None:
    """Public {slug, name} for a job's site, or None."""
    return {"slug": site.slug, "name": site.name} if site else None


async def check_sites_key(db) -> None:
    """Fail fast at startup when sites exist but their key can't be decrypted.

    Args:
        db: An async SQLAlchemy session.

    Raises:
        SiteKeyError: If SITES_ENCRYPTION_KEY is missing or doesn't match the stored sites.
    """
    site = (await db.execute(select(Site).limit(1))).scalar_one_or_none()
    if site is not None:
        decrypt_secret(site.ghost_admin_key_enc)


def ghost_run_config(site: Site | None) -> dict:
    """Build the LangGraph run config that tells publisher_node where to publish.

    Credentials go in config, not state: the worker stores the whole state in
    jobs.result, and the Admin key must never be persisted in clear text.

    Args:
        site: The job's site, or None for jobs that predate any site.

    Returns:
        {"configurable": {"ghost": {api_url, api_key, author_id} | None}}.

    Raises:
        SiteKeyError: If the stored key can't be decrypted.
    """
    if site is None:
        return {"configurable": {"ghost": None}}
    return {"configurable": {"ghost": {
        "api_url": site.ghost_api_url,
        "api_key": decrypt_secret(site.ghost_admin_key_enc),
        "author_id": site.ghost_author_id,
    }}}
