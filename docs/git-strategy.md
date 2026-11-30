# Git strategy

Trunk-based: one protected `main` branch, short-lived feature branches, and releases as explicit button clicks. Nothing deploys on merge.

## Branches

```
main                 ← the only long-lived branch (protected)
feature/42-slug      ← all work; branch from main, PR into main
```

- Never commit directly to `main`: a PR is required, and the checks `docker / lint` and `docker / build-test` must pass (shared [`docker-ci`](https://github.com/christancho/github-workflows)).
- Merge commits only (squash and rebase are disabled). No approval is required; outside contributors can't merge, and their workflows only run after the maintainer approves them.
- There are no `dev` / `stg` branches anymore (removed 2026-11-30). `stg` is now an **image tag**, not a branch.

## Starting work

```bash
git checkout main && git pull
git checkout -b feature/42-add-login
```

## Commits and PRs

Conventional commits, no emojis (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`). PRs target `main`, with a Summary, a Test plan and one `Closes #N` per issue (the board automation keys off it).

## Releases (Actions tab)

| Button | You choose | What happens |
|---|---|---|
| **new release candidate** | patch / minor / major | next version computed (e.g. v1.0.0 → `v1.0.1-rc.1`), tagged on main, built for amd64 + arm64, smoke-tested on both against the published images, scanned → GitHub prerelease. Deploys nothing. |
| **deploy stg** | version, optional (empty = newest RC; older = rollback) | moves the `stg` image tag; the maintainer's Portainer stack (which serves writer.christianmendieta.ca) redeploys right away via its own runner |
| **promote** | candidate, optional (empty = what stg runs) | the same images become `vX.Y.Z` + `stable` + `latest`, plus a stable release. Nothing rebuilt. |

Version tags and releases are immutable. Image tags: `stg` (maintainer's instance), `stable`/`latest` (users), `vX.Y.Z[-rc.N]` (pinned, never move).

## GitHub Projects automation

| Status change | Trigger | Workflow |
|---|---|---|
| → Backlog | issue opened | `issue-to-backlog.yml` |
| Ready → In Progress | `feature/{issue}-…` branch pushed | `issue-to-in-progress.yml` |
| → In Review | PR into `main` with `Closes #N` | `issue-to-in-review.yml` |
| → Done | that PR merged into `main` | `issue-to-done.yml` |

`.github/project-config.json` holds the board's GraphQL node IDs; don't hand-edit it. Workflows use the `GH_PAT` secret and the `PROJECT_NUMBER` variable.

## Branch rules

Rulesets on `main`: PR required (0 approvals, merge commits only), required CI checks, no deletion / force-push. Tag ruleset on `v*`: tags can't be moved or deleted.
