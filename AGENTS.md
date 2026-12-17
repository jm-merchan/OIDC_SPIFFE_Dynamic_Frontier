# Repository Guidelines

## Project Structure & Module Organization

- Root notebooks `01`–`10` cover Agent Registry. Notebooks `11`–`16` extend the same lab with dynamic credentials for OpenAI, Claude, and xAI, and with LangSmith traces. Keep the two-digit prefixes. The installer selects cells from the first ten notebooks.
- `portal/` contains the FastAPI backend. Its Astro/Vue frontend lives in `portal/web/src/`, with icons and static assets in `portal/web/public/`.
- For scenario 2, `scripts/demo/notebooks.py` copies `frontier/portal/` over the base portal. Check both versions of a file before changing shared behavior. Keep scenario-specific changes in the overlay.
- `scripts/demo/` contains provisioning, lifecycle commands, probes, and regression tests.

## Build, Test, and Development Commands

Follow `README.md` for macOS, Podman, and Minikube prerequisites. See `FRONTIER.md` for provider configuration.

- `./demo.sh check --scenario 2` checks prerequisites.
- `./demo.sh start --scenario 2 --dry-run` previews deployment.
- `./demo.sh start --scenario 2` serves the merged portal at `http://localhost:28088`. Switching scenarios ends browser sessions.
- From `portal/web/`, run `npm ci`, then `npm run dev` for local development or `npm run build` to compile the base frontend.

## Coding Style & Naming Conventions

Use four spaces and snake_case in Python. Use two spaces, camelCase identifiers, and PascalCase Vue component filenames in TypeScript/Vue. Follow the existing `<script setup lang="ts">` pattern. Route Spanish UI strings through `t()` and update the English catalogs in `src/lib/`.

## Testing Guidelines

Run these commands from the repository root after installing the lab dependencies.

```bash
state="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie"
PYTHONPATH=. "$state/venv-agente/bin/python" -B -m unittest discover -s scripts/demo
npm --prefix portal/web test
```

Name Python tests `test_*.py` and Node tests `portal/web/tests/*.test.mjs`. Cover allowed and denied operations and verify credential redaction. `./demo.sh verify` performs billable inference. The live CIBA test sends real email.

## Security & Configuration

Keep credentials in the private state directory. Set `.env` permissions to `0600`. Remove tokens, personal data, and secrets from notebook outputs and screenshots.

## Commit & Pull Request Guidelines

This checkout has no Git history to establish a commit convention. Use short imperative subjects. Describe affected scenarios, link relevant issues, list tests run, and include sanitized screenshots for UI changes.
