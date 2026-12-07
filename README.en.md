# Geese-in-the-Box v2: OpenShell-Dedicated AI Agent Isolation Sandbox

[![CI Sandbox & OpenShell Audit Test](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml/badge.svg)](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

English | [日本語](README.md)

## 📌 Overview
**Geese-in-the-Box v2** is an isolation sandbox for autonomous AI agents (FreeHand, Goose, OpenCode, OpenClaw, DeepSeek Harness `dsh`, Hermes) built on **slim CLI container images** and **NVIDIA OpenShell 0.1.11** (Landlock, L7 policies, provider boundary injection, and OCSF audit logs).

> [!NOTE]
> The legacy Docker Compose stack (Squid + Nginx + Dozzle + noVNC desktop) is preserved under the **`v1-docker-squid`** tag. If you need the legacy GUI/noVNC setup, check out `v1-docker-squid`.

---

## 🏛️ Architecture (v2 OpenShell-Dedicated)
1. **Slim Single-Stage CLI Images (`goose/Dockerfile`, `docker/Dockerfile.*`)**:
   - All 6 agent images use a single `AS cli` stage without GUI dependencies (X11, Xfce4, noVNC, Fcitx5, or Electron).
   - `./bin/build-verified-image.sh` builds profile-based images with SBOM (`python-packages.json`), `pip-audit`, and image digest recording.
2. **OpenShell 0.1.11 Declarative Policies (`openshell/`)**:
   - `openshell/render-policy.py` generates per-agent minimal `read_only` / `read_write` Landlock paths and binary-scoped L7 network policies, validated by `openshell/validate-policy.py` and `openshell policy lint`.
   - For Provider boundary injection, run `make openshell-setup-providers` to import `openshell/providers/*.yaml` (`openai`, `anthropic`, `gemini`, `openrouter`, `local-openai`) and register configured API keys as bare keys. Setting `OPENSHELL_PROVIDER` suppresses blanket commercial LLM rules in the base policy and restricts egress to the attached provider.
   - Agents with web UIs (`dsh`: `4000`, `openclaw`: `18789`) can be exposed directly via `EXPOSE_WEB=1` (`--expose`) at `http://default--<sandbox>.openshell.localhost:<port>/`.
3. **Host-Side Control Panel & Metering (`control-panel/`)**:
   - Started on the host (`127.0.0.1:8000`) via `make control` to manage emergency killswitch, temporary domain exemptions, and `GET /api/openshell/denied` OCSF logs.
   - Ingests numeric fields from FreeHand `journal.jsonl` (`kind == "model_call"`) via `POST /api/telemetry/freehand` and `FREEHAND_JOURNAL_PATH`, supporting `SESSION_COST_BUDGET_USD` / `SESSION_TOKEN_BUDGET` (including `cost_usd: null` fallback) with `AUTO_KILLSWITCH_ON_BUDGET=true`, and Prometheus `GET /metrics` (unauthenticated by default; set `METRICS_REQUIRE_AUTH=true` to require auth).
4. **Post-Session Workspace Audit (`bin/audit-workspace.py`)**:
   - Scans `workspace/` for non-sample `.git/hooks`, dangerous `.git/config` directives, and raw secret leaks.

---

## 🚀 Quickstart

### Prerequisites
- Docker Engine
- [NVIDIA OpenShell CLI / Gateway](https://github.com/NVIDIA/OpenShell) (`0.1.11+`, `openshell status` Connected)
- `uv`

### Common Commands
```bash
# Launch interactive CLI launcher
make menu

# Run an agent in an OpenShell sandbox
make openshell-run AGENT=freehand
# With loopback Web UI (--expose), GPU passthrough, and dev profile
EXPOSE_WEB=1 USE_GPU=1 POLICY_PROFILE=dev make openshell-run AGENT=dsh

# Start Control Panel on host (http://127.0.0.1:8000/)
make control

# Build a verified slim CLI image with SBOM
make build-verified AGENT=freehand PROFILE=minimal

# Validate OpenShell policies / run live E2E verification
make openshell-validate
make openshell-verify-e2e

# Workspace audit / unit tests / lint
make audit-workspace
make test-unit
make lint
```

See [openshell/gateway.toml.example](openshell/gateway.toml.example) (Schema Version 2) for gateway configuration.

---

## License
This project is licensed under the [MIT License](LICENSE).
