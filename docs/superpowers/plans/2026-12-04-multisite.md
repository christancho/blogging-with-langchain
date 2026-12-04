# Multi-site publishing: implementation plan

Spec: docs/superpowers/specs/2026-12-03-multisite-design.md. Issue #147.
Every step is test-first (RED, then GREEN).

1. Secrets: `api/site_crypto.py` encrypt/decrypt with Fernet, key from
   `SITES_ENCRYPTION_KEY`; clear error when the key is missing or wrong.
   -> tests/api/test_site_crypto.py
2. Model: `Site` + `Job.site_id` (FK, nullable for jobs that predate any site),
   one default enforced by a partial unique index. Migration `f1a7c3e9b2d4`:
   creates the table, adds the column, seeds the default site from GHOST_* env
   (encrypted) and backfills jobs. No env = no seed. Env without key = clear failure.
   -> tests/api/test_migrations.py
3. Publishing: `GhostCMSTool` takes url/key/author explicitly. `publisher_node`
   reads them from LangGraph `config["configurable"]["ghost"]`, never from state,
   because the worker stores the whole state in `jobs.result`.
   Worker, REST publish and MCP publish load the job's site and pass its creds.
   -> tests/test_tools.py, tests/api/test_worker_publish.py, test_jobs.py, test_mcp_tools.py
4. Site selection: REST `POST /jobs {site}` and MCP `generate_blog(site=)` take a
   slug; default site when omitted; unknown/disabled slug = 422 / ToolError.
   Retry keeps the site. Job payloads include `site` (slug + name).
5. Sites API: `GET/POST /sites`, `PUT/DELETE /sites/{id}`, `POST /sites/{id}/test`.
   Key is write-only (`has_key`). First site becomes default. Default can't be
   disabled or deleted; a site with jobs can't be deleted. MCP `list_sites()`.
   -> tests/api/test_sites.py
6. Startup: refuse to start when sites exist and the key is missing.
7. UI: Settings > Sites page (list, add/edit, test, make default), site picker on
   New Post, site column in Queue/History. -> jest for lib/api.ts.
8. Docs + .env.example + compose: `SITES_ENCRYPTION_KEY`. GHOST_* stay until the
   follow-up cleanup (only the migration reads them).
