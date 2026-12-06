# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

PokeManager, the CSCI E-90 final project: a Pokémon card collection manager. It shows Bedrock (Claude vision) and AgentCore (Gateway, Policy/Cedar, Runtime).
- Design: `docs/superpowers/specs/2026-11-27-pokemanager-design.md`
- Plans: `docs/superpowers/plans/`
- Spike findings: `docs/superpowers/spikes/2026-11-findings.md`
- Plan 1 (layers 1–2) and Plan 1b (collection value chart: `price_history` table, daily TCGdex refresh Lambda, Chart.js charts, Frank's 100 seeded cards) are built; Plan 2 (governed assistant: AgentCore Runtime + Gateway, interceptor, 16 Cedar policies, confirmations, marketplace, Shop returns, Admin Agent Activity) is built — spec `docs/superpowers/specs/2026-11-30-governed-assistant-design.md`. Live scenario run: `PM_LIVE=1 pytest tests/scenarios`.
- Front page (spec `docs/superpowers/specs/2026-12-02-front-page-design.md`) is built: daily `RefreshFrontPage` Lambda (06:15 UTC) fills the `frontpage` table with news (Google News + PokemonBlog RSS), drops and Boston card shops (Overpass, with mirrors); `/nearby` for opt-in location; header sign-in dropdown via Cognito `USER_PASSWORD_AUTH`.
- Grading-guide Knowledge Base (`PokeManagerKnowledge` stack, `infra/stacks/knowledge.py`): S3 Vectors + Titan Embeddings V2 over `src/pokemanager/grading/grading_guide.md`; `KB_ID` reaches the Grade Lambda and the Grading tools; ingestion re-runs on deploy when the guide changes.
- Admin console (spec `docs/superpowers/specs/2026-12-02-admin-console-design.md`):
  - a live risk-scored decision feed at `/admin`, a session timeline, and return-exception approvals (`admin_override`
    rows);
  - all-users Orders, and Usage;
  - a public `/architecture` tab with clickable diagrams (`src/pokemanager/web/architecture_details.json` holds the drawer text; keep it in step with the SVG ids in `architecture.html`).
- Live tab (`/live`, spec `docs/superpowers/specs/2026-12-05-live-trace-design.md`): Add card / Assistant on the left; on the right the matching lane diagram (`_live_lanes.html`) lights from the upload script's `pm:upload` events, the status poll's `data-upload-status`, and the chat stream's `pm:tool`/`pm:chat` events (`_live_js.html`); per-user replayable history from uploads + decisions (`web/live_history.py`). Collectors only; `/add` and the chat panel are unchanged when `next` is absent.

Layout:
- `src/pokemanager/`: domain logic, repos, pipeline and the FastAPI web app.
- `infra/`: AWS CDK (Python).
- `scripts/`: seed scripts.
- `spikes/`: throwaway code, never imported by `src/`.

## Commands

```sh
uv venv .venv --python 3.12 && uv pip install -e ".[dev,infra]"   # setup
.venv/bin/python -m pytest -q                                    # tests
.venv/bin/ruff check src tests infra                             # lint
set -a; source .env; set +a
cdk synth -c budget_email=<email>                                # synth
cdk deploy --all -c budget_email=<email>                         # deploy (see docs/runbook.md)
```

## AWS credentials

- `.env` holds long-lived IAM user access keys (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`) for IAM user `apacheco` in account `970290366838`. The file is gitignored and must stay that way.
- The AWS MCP server signs requests with its own credentials, not this repo's keys. To act as the repo's identity, load `.env` into the shell first:

  ```sh
  set -a; source .env; set +a
  aws sts get-caller-identity   # verify the identity
  ```

- Never print secret values from `.env`. Mask them when inspecting the file.

## Git

- Remote: `origin` on github.com (`anotherpullrequest/csci-e90-final-project`). Work on `development`; PRs target `main`.
