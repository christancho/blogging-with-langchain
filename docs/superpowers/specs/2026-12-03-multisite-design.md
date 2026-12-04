# Multi-site publishing (short design)

Date: 2026-12-03. Status: waiting for Chris's approval.

## Why

One writer instance must publish to more than one Ghost blog: christianmendieta.ca
today, boralio.ai next (cms.boralio.ai, pending). Chris decided on 2026-12-03 to
use one instance with per-site config managed from the web UI, not a second
deployment and not env vars.

## Goals

- A list of sites, each with its own Ghost URL, Admin API key and author id.
- Choose the site per job: `generate_blog(site=...)`, plus a site picker on New Post.
- Publishing (auto or manual, UI or MCP `publish_blog`) goes to the job's site.
- Ghost credentials live in Postgres, encrypted; the API and UI never return a saved key.
- Production keeps working unchanged on deploy (existing site migrated automatically).

## Non-goals

- Per-site tone, word count, prompts or LLM settings (global settings stay global).
- Cross-posting one job to several sites.
- Multiple users or per-site permissions.

## Approaches

1. Sites table in Postgres, secrets encrypted, managed in a Sites screen. Picked (Chris, Dec 3).
2. Per-site env vars or a JSON blob in Infisical. Rejected: Chris wants to add sites from the UI without a redeploy.
3. One deployment per site. Rejected by Chris on Dec 3: double the infra for the same app.

## Design

Data
- New table `sites`: id, slug (unique, e.g. `christianmendieta`, `boralio`), name,
  ghost_api_url, ghost_admin_key_enc, ghost_author_id (nullable), is_default, enabled, created_at.
- `jobs.site_id` (FK to sites). Every new job gets one: the requested site, or the default.
- Encryption: Fernet (`cryptography`) with one key from a new env var
  `SITES_ENCRYPTION_KEY`. Missing key = the app refuses to start once any site exists.
  The key itself is infra: DevOps adds it to Infisical and the stack.

Migration (alembic)
- Creates `sites`, adds `jobs.site_id`.
- If `GHOST_API_URL`/`GHOST_API_KEY` are set, seeds one default site from them
  (christianmendieta.ca) and backfills every existing job with it.
- After this ships and is verified, GHOST_* env vars are removed from compose/Infisical
  in a follow-up (code no longer reads them).

Backend
- `GhostCMSTool` takes url/key/author explicitly instead of reading `Config`.
- `publisher_node` gets the site's credentials from the job (worker and both publish paths).
- REST: `GET/POST /sites`, `PUT/DELETE /sites/{id}`, `POST /sites/{id}/test`
  (calls Ghost Admin `/site/` to check URL+key). Key is write-only: responses show
  `has_key: true`. A site with jobs can be disabled, not deleted.
- MCP: `generate_blog(..., site=None)` takes a slug; `publish_blog(job_id)` uses the job's
  site; new `list_sites()` so agents can see valid slugs. Unknown/disabled slug = clear error.

UI
- New Sites page under Settings: table (name, URL, default, enabled), add/edit form,
  "Test connection" button, "Make default".
- New Post: site dropdown (preselected default). Queue/History: show the site per job.

Tests (TDD)
- Encryption round-trip and "key never in responses".
- Migration seeds from env and backfills jobs; no env = no seed.
- generate_blog with/without site, unknown slug; publish goes to the job's site (Ghost mocked).
- Sites CRUD + test endpoint (Ghost mocked).

## Left to the builder

Exact column types, UI layout details, error copy.

## Rollout

1. PR with code + migration, CI green.
2. DevOps adds `SITES_ENCRYPTION_KEY` to Infisical and the stack before the deploy.
3. Chris deploys (RC -> stg -> promote); verify christianmendieta.ca still publishes.
4. Add the Boralio site from the UI once DevOps has cms.boralio.ai and its Admin key.
