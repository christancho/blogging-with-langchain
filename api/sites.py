"""Site lookup and the Ghost credentials handed to the publisher."""
from api.models import Site
from api.site_crypto import decrypt_secret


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
