# Fresh-checkout verification: commit fce7ff7 (2026-12-14)

Steps (README "Quick start"), in an empty directory on the sandbox host:

1. `git clone --branch develop/aakshara-v4 https://github.com/Manima-group/Aakshara-by-manima.git` → HEAD `fce7ff7`.
2. `cp .env.example .env`, then replace every `change-me…` value with random secrets (0 placeholders left).
   Sandbox-only additions: `EXTRA_CA_FILE` and `BUILD_NETWORK=host` (TLS-inspecting proxy), plus
   `--build-arg HTTPS_PROXY` and `--build-arg OS_UPGRADE=false` (the Debian/Alpine mirrors are blocked here; CI builds with `OS_UPGRADE=true`).
3. `docker compose -p aakfresh up -d --build --wait`. All services were healthy: postgres, redis, migrate (exit 0, seeded), api, worker, scheduler, web.
   `/health/ready` → `{"status":"ready"}`; web `/` → 200.
4. Web e2e against the fresh stack: **13 passed**, 7 opt-in screenshot jobs skipped. This includes the parent journey on fresh dues: sandbox payment → receipt issued by the worker → signed PDF fetched (16.5 s).
5. Workspace column contract: pass for school-a (20 lists), school-b (13), college-c (23).
6. API suite from the clean clone (`uv sync --frozen && uv run pytest`): **185 passed** in 62.7 s.

Finding: the first attempt reused an existing `aakshara` Postgres volume from an earlier stack. Role passwords are set only when a volume is first created, so the new `.env` passwords were rejected (`password authentication failed for user "aakshara_owner"`). A new machine does not hit this. The README now explains how to reset (`docker compose down -v`, which deletes local data) or use `-p <name>`.

GitHub Actions at the same commit: `ci` run 49393560453 (API, Web, Mobile, E2E, Compose smoke, Terraform: all success) and `security` run 49393560352 (dependency audit + bandit, Trivy config, Trivy image + SBOM for api and web, gitleaks: all success).
