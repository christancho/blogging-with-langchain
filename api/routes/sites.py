import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, field_validator
from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_auth
from api.db import get_db
from api.ghost_admin import fetch_ghost_site
from api.models import Job, Site
from api.site_crypto import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/sites", tags=["sites"])

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")
# Ghost Admin API keys are "<id>:<hex secret>".
_KEY_RE = re.compile(r"^[0-9a-f]+:[0-9a-f]+$")


def _check_url(v: str | None) -> str | None:
    if v is not None and not re.match(r"^https?://\S+$", v):
        raise ValueError("ghost_api_url must start with http:// or https://")
    return v.rstrip("/") if v else v


def _check_name(v: str | None) -> str | None:
    if v is not None and not v.strip():
        raise ValueError("name can't be empty")
    return v.strip() if v else v


def _check_key(v: str | None) -> str | None:
    if v and not _KEY_RE.match(v.strip()):
        raise ValueError("ghost_admin_key must look like <id>:<hex secret> (Ghost > Integrations)")
    return v.strip() if v else v


class SiteCreate(BaseModel):
    slug: str
    name: str
    ghost_api_url: str
    ghost_admin_key: str
    ghost_author_id: str | None = None
    enabled: bool = True

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not _SLUG_RE.match(v):
            raise ValueError("slug: lowercase letters, digits and dashes (max 50)")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _check_name(v)

    @field_validator("ghost_api_url")
    @classmethod
    def _url(cls, v):
        return _check_url(v)

    @field_validator("ghost_admin_key")
    @classmethod
    def _key(cls, v):
        return _check_key(v)


class SiteUpdate(BaseModel):
    name: str | None = None
    ghost_api_url: str | None = None
    ghost_admin_key: str | None = None  # empty/omitted = keep the stored key
    ghost_author_id: str | None = None
    enabled: bool | None = None
    is_default: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _check_name(v)

    @field_validator("ghost_api_url")
    @classmethod
    def _url(cls, v):
        return _check_url(v)

    @field_validator("ghost_admin_key")
    @classmethod
    def _key(cls, v):
        return _check_key(v)


def _serialize(site: Site) -> dict:
    """Public view of a site. The Admin key is write-only: only has_key is exposed."""
    return {
        "id": site.id,
        "slug": site.slug,
        "name": site.name,
        "ghost_api_url": site.ghost_api_url,
        "ghost_author_id": site.ghost_author_id,
        "is_default": site.is_default,
        "enabled": site.enabled,
        "has_key": bool(site.ghost_admin_key_enc),
        "created_at": site.created_at.isoformat() if site.created_at else None,
    }


async def _get(db: AsyncSession, site_id: int) -> Site:
    site = await db.get(Site, site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    return site


@router.get("")
async def list_sites(db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """List all sites, default first."""
    rows = await db.execute(select(Site).order_by(Site.is_default.desc(), Site.name))
    return [_serialize(s) for s in rows.scalars().all()]


@router.post("", status_code=201)
async def create_site(body: SiteCreate, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Add a site. The first site becomes the default and adopts jobs that have no site."""
    if (await db.execute(select(Site).where(Site.slug == body.slug))).scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"A site with slug '{body.slug}' already exists")
    has_default = (await db.execute(select(exists().where(Site.is_default)))).scalar()
    if not has_default and not body.enabled:
        raise HTTPException(status_code=409, detail="The first site becomes the default, so it must be enabled")
    site = Site(
        slug=body.slug,
        name=body.name,
        ghost_api_url=body.ghost_api_url,
        ghost_admin_key_enc=encrypt_secret(body.ghost_admin_key),
        ghost_author_id=body.ghost_author_id or None,
        enabled=body.enabled,
        is_default=not has_default,
    )
    db.add(site)
    if site.is_default:
        # Jobs created before any site existed (no GHOST_* at migration time) publish here.
        await db.flush()
        await db.execute(update(Job).where(Job.site_id.is_(None)).values(site_id=site.id))
    await db.commit()
    await db.refresh(site)
    return _serialize(site)


@router.put("/{site_id}")
async def update_site(
    site_id: int, body: SiteUpdate, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)
):
    """Edit a site. Setting is_default moves the default flag here."""
    site = await _get(db, site_id)
    enabled = site.enabled if body.enabled is None else body.enabled
    if site.is_default and not enabled:
        raise HTTPException(status_code=409, detail="The default site can't be disabled; make another site the default first")
    if body.is_default and not enabled:
        raise HTTPException(status_code=409, detail="A disabled site can't be the default")
    if body.is_default is False and site.is_default:
        raise HTTPException(status_code=409, detail="Make another site the default instead")
    if body.ghost_api_url is not None and body.ghost_api_url != site.ghost_api_url and not body.ghost_admin_key:
        # Otherwise "Test connection" would sign a token with the stored key and send it to the new URL.
        raise HTTPException(status_code=422, detail="Changing the Ghost URL requires re-entering the Admin API key")

    if body.name is not None:
        site.name = body.name
    if body.ghost_api_url is not None:
        site.ghost_api_url = body.ghost_api_url
    if body.ghost_admin_key:
        site.ghost_admin_key_enc = encrypt_secret(body.ghost_admin_key)
    if "ghost_author_id" in body.model_fields_set:
        site.ghost_author_id = body.ghost_author_id or None
    site.enabled = enabled
    if body.is_default and not site.is_default:
        # Clear the old default first: the one-default unique index is checked per row.
        await db.execute(update(Site).where(Site.is_default).values(is_default=False))
        site.is_default = True
    await db.commit()
    await db.refresh(site)
    return _serialize(site)


@router.delete("/{site_id}", status_code=204)
async def delete_site(site_id: int, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Delete a site that has no jobs and isn't the default."""
    site = await _get(db, site_id)
    if site.is_default:
        raise HTTPException(status_code=409, detail="The default site can't be deleted")
    if (await db.execute(select(exists().where(Job.site_id == site.id)))).scalar():
        raise HTTPException(status_code=409, detail="This site has jobs; disable it instead of deleting it")
    await db.delete(site)
    await db.commit()
    return Response(status_code=204)


@router.post("/{site_id}/test")
async def test_site(site_id: int, db: AsyncSession = Depends(get_db), _: str = Depends(require_auth)):
    """Check the stored URL and Admin key against Ghost (GET /ghost/api/admin/site/)."""
    site = await _get(db, site_id)
    try:
        info = await fetch_ghost_site(site.ghost_api_url, decrypt_secret(site.ghost_admin_key_enc))
    except Exception as e:  # reported to the UI, not swallowed
        print(f"[sites] connection test failed for {site.slug}: {e}")
        return {"ok": False, "error": str(e)}
    return {"ok": True, "site_title": info.get("title")}
