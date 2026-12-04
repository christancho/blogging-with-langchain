"""Minimal async Ghost Admin API client used to verify a site's URL and key."""
import httpx

from agentic.tools.ghost_cms import ghost_admin_token


async def fetch_ghost_site(api_url: str, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Call Ghost Admin `GET /site/` to check that the URL and Admin key work.

    Args:
        api_url: The Ghost site URL (e.g. https://christianmendieta.ca).
        api_key: The Admin API key ("id:hexsecret").
        transport: Optional httpx transport (tests).

    Returns:
        The "site" object Ghost returns (title, url, version...).

    Raises:
        RuntimeError: With a readable message when Ghost can't be reached or rejects the key.
    """
    url = f"{api_url.rstrip('/')}/ghost/api/admin/site/"
    try:
        token = ghost_admin_token(api_key)
        async with httpx.AsyncClient(timeout=15, transport=transport) as client:
            resp = await client.get(url, headers={"Authorization": f"Ghost {token}"})
    except httpx.RequestError as e:
        raise RuntimeError(f"Could not reach {url}: {e}") from e
    except ValueError as e:  # malformed key (split / fromhex)
        raise RuntimeError(f"Admin API key is malformed: {e}") from e
    if resp.status_code != 200:
        raise RuntimeError(f"Ghost answered {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("site", {})
