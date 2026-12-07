# Geese-in-the-Box v2

[![CI Sandbox & OpenShell Audit Test](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml/badge.svg)](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

English | [日本語](README.md)

## Overview
**Geese-in-the-Box v2** is an isolation sandbox for CLI-based AI agents built on **NVIDIA OpenShell 0.1.11** (Landlock filesystem restrictions, L7 network policies, provider boundary injection, and OCSF audit logs).

> [!NOTE]
> The legacy Docker Compose stack (Squid + Nginx + Dozzle + noVNC desktop) is preserved under the **`v1-docker-squid`** tag. If you need the legacy GUI/noVNC setup, check out `v1-docker-squid`.

## Available Agents

All 6 agents are built as slim single-stage CLI images (`AS cli`) without GUI dependencies. See [Agent Comparison (Japanese)](docs/domain/agents_comparison.md) for Landlock paths and build details.

| `AGENT` Value | Agent | Summary | Web UI (`EXPOSE_WEB=1`) |
| :--- | :--- | :--- | :--- |
| `freehand` | **Microsoft FreeHand** | Minimal Python agent harness (single bash tool, self-editing context, `journal.jsonl` metering) | When running `freehand web` |
| `goose` | **Goose** | Block CLI agent (official release binary, x86_64 / ARM64) | `goose serve` (`3284`) |
| `opencode` | **OpenCode** | Node-based OSS coding agent (`@opencode/cli`) | Optional |
| `openclaw` | **OpenClaw 2.0** | Node 24 autonomous agent with bundled Control UI | `18789` |
| `dsh` | **DeepSeek Harness (`dsh`)** | Node 24 agent harness | `4000` |
| `hermes` | **Hermes Agent** | Nous Research CLI agent | None |

## Supported LLM Providers (Boundary Injection)

Running `make openshell-setup-providers` registers OpenShell providers from host environment variables so API keys stay at the host boundary outside the sandbox. When `OPENSHELL_PROVIDER` is set, blanket commercial LLM rules in the base policy are suppressed and egress is limited to the attached provider.

| `OPENSHELL_PROVIDER` Value | Target | Host Environment Variable |
| :--- | :--- | :--- |
| `openai` | OpenAI API | `OPENAI_API_KEY` |
| `anthropic` | Anthropic API | `ANTHROPIC_API_KEY` |
| `gemini` | Google Gemini API | `GEMINI_API_KEY` |
| `openrouter` | OpenRouter API | `OPENROUTER_API_KEY` |
| `local-openai` | Local OpenAI-compatible LLM (e.g., Ollama) | `LOCAL_LLM_API_KEY` |

## Components
1. **Slim Single-Stage CLI Images (`goose/Dockerfile`, `docker/Dockerfile.*`)**:
   - `./bin/build-verified-image.sh` builds profile-based images (`profiles/*.yaml`) with SBOM (`python-packages.json`), `pip-audit`, and image digest recording.
2. **OpenShell 0.1.11 Declarative Policies (`openshell/`)**:
   - `openshell/render-policy.py` generates per-agent minimal `read_only` / `read_write` Landlock paths and binary-scoped L7 network policies from `openshell/agents.yaml`, validated by `openshell/validate-policy.py` and `openshell policy lint`.
   - Generated policies are saved to `data/last-policy-<sandbox>.yaml` so the Control Panel can restore them after a killswitch block.
   - Agents with web UIs (`dsh`: `4000`, `openclaw`: `18789`) can be exposed via `EXPOSE_WEB=1` (`--expose`) at `http://default--<sandbox>.openshell.localhost:<port>/`.
3. **Host-Side Control Panel & Metering (`control-panel/`)**:
   - Started on the host (default `127.0.0.1:8000`) via `make control` to manage emergency killswitch, temporary domain exemptions, and `GET /api/openshell/denied` OCSF logs.
   - Periodically monitors numeric fields from FreeHand `journal.jsonl` (`kind == "model_call"`) in the background, supporting `SESSION_COST_BUDGET_USD` / `SESSION_TOKEN_BUDGET` with `AUTO_KILLSWITCH_ON_BUDGET=true`, and Prometheus `GET /metrics` (unauthenticated by default; set `METRICS_REQUIRE_AUTH=true` to require auth).
4. **Post-Session Workspace Audit (`bin/audit-workspace.py`)**:
   - Automatically runs against `workspace/` when `openshell/run-agent.sh` exits (skippable via `SKIP_AUDIT=1`) to check for non-sample `.git/hooks`, dangerous `.git/config` directives, and raw secret leaks.

## Quickstart

### Prerequisites
- Docker Engine
- [NVIDIA OpenShell CLI / Gateway](https://github.com/NVIDIA/OpenShell) (`0.1.11+`, `openshell status` Connected)
- `uv`

### Common Commands
```bash
# Launch interactive CLI launcher (agent, GPU, and provider selection)
make menu

# Register Provider profiles from host environment variables
make openshell-setup-providers

# Run an agent in an OpenShell sandbox
make openshell-run AGENT=freehand

# Run with a commercial API or local LLM provider
OPENSHELL_PROVIDER=openai make openshell-run AGENT=freehand
OPENSHELL_PROVIDER=local-openai make openshell-run AGENT=goose

# With loopback Web UI (--expose), GPU passthrough, and dev profile
EXPOSE_WEB=1 USE_GPU=1 POLICY_PROFILE=dev make openshell-run AGENT=dsh

# Start Control Panel on host (http://127.0.0.1:8000/)
make control

# Build a verified slim CLI image with SBOM
make build-verified AGENT=freehand PROFILE=minimal

# Policy validation / live E2E / workspace audit / unit tests / lint
make openshell-validate
make openshell-verify-e2e
make audit-workspace
make test-unit
make lint
```

See [openshell/gateway.toml.example](openshell/gateway.toml.example) (Schema Version 2) for gateway configuration.

## Documentation
Detailed architecture and operational guides (in Japanese) are indexed in [docs/README.md](docs/README.md).

## License
This project is licensed under the [MIT License](LICENSE).
