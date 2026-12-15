# Delivery process

How work moves from an idea to a release in this repository.

## Flow

```
GitHub Issue -> feature/<issue#>-<slug> from dev -> PR to dev -> PR to uat -> PR to release
```

- Hotfixes branch from `release` and are merged back into `dev`.
- One issue per unit of work. The issue states scope and "done when". Approval of the
  scope on the issue is gate G1.
- Branch names: `feature/<issue#>-<short-slug>`, for example `feature/12-catalog-module`.
- Commits: a short subject, plus at most a few short bullets when the change needs them.
- Merge method into `dev`: squash, so every PR is one commit with a clear subject.

## Gates

| Gate | What | Who |
|---|---|---|
| G1 | Scope approved on the issue | Product owner |
| G2 | Every PR has one approval | A reviewer other than the author when a second maintainer exists |
| G3 | PR `dev` to `uat` | Lead |
| G4 | PR `uat` to `release` | Owner |

## Checks before merge

The same checks run in two places:

- `scripts/ci.sh` on a developer machine. Its output is pasted on the PR.
- `.github/workflows/ci.yml` on GitHub Actions. The template lives in
  `docs/github-templates/workflows/ci.yml`. Copy it to `.github/workflows/` once the
  pushing account has the `workflow` permission.

Checks: backend lint, format, strict types, tests; frontend types, tests, build;
infra compose validation.

## Releases

1. Promote `dev` to `uat`, then to `release` through PRs.
2. Tag `release` with a SemVer tag, for example `v0.1.0`.
3. Add the version to `CHANGELOG.md` (Keep a Changelog format).
4. Publish a GitHub Release with the changelog entry.
5. Write the stakeholder summary in the team wiki.

## Where things live

| What | Where |
|---|---|
| Work items | GitHub Issues |
| Technical docs | `docs/` |
| Stakeholder summaries | Team wiki |
| Non-technical files | `local/` (gitignored) |

## Repository layout

```
backend/     FastAPI service, worker, migrations, tests
frontend/    guest app, operations app, shared packages
print-agent/ LAN printer bridge
infra/       compose files, Terraform module, per-client config
docs/        process, design, security, runbooks, reference
scripts/     local tooling, including ci.sh
```
