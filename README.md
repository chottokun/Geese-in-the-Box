# Geese-in-the-Box v2: OpenShell 専任 AI エージェント隔離サンドボックス

[![CI Sandbox & OpenShell Audit Test](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml/badge.svg)](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

[English](README.en.md) | 日本語

## 📌 概要
**Geese-in-the-Box v2** は、自律型 AI エージェント（FreeHand / Goose / OpenCode / OpenClaw / DeepSeek Harness `dsh` / Hermes）を **軽量 CLI イメージ** と **NVIDIA OpenShell 0.1.11**（Landlock + L7 ポリシー制御 + Provider 境界注入 + OCSF 監査ログ）で隔離実行するためのサンドボックス基盤です。

> [!NOTE]
> 旧 Docker Compose（Squid + Nginx + Dozzle + noVNC 仮想デスクトップ）構成は **`v1-docker-squid`** タグに凍結保存されています。GUI（noVNC）構成が必要な場合は `git checkout v1-docker-squid` を参照してください。

---

## 🏛️ アーキテクチャ（v2 OpenShell 専任構成）
1. **軽量 CLI 単一ステージイメージ (`goose/Dockerfile`, `docker/Dockerfile.*`)**:
   - 全 6 エージェントのコンテナイメージは GUI 依存（X11 / Xfce4 / noVNC / Fcitx5 / Electron）を含まない `AS cli` 単一ステージ構成です。
   - `./bin/build-verified-image.sh` により、`profiles/*.yaml` に基づくビルド時パッケージ同梱・SBOM（`python-packages.json`）・`pip-audit`・イメージダイジェスト記録を行えます。
2. **OpenShell 0.1.11 宣言的ポリシー制御 (`openshell/`)**:
   - `openshell/render-policy.py` がエージェント別の最小 `read_only` / `read_write`（Landlock）と L7 バイナリ限定ネットワークルールを生成し、`openshell/validate-policy.py` および `openshell policy lint` で検証します。
   - Provider 境界注入を利用する場合は、`make openshell-setup-providers` で `openshell/providers/*.yaml`（`openai`, `anthropic`, `gemini`, `openrouter`, `local-openai`）を一括登録できます。`OPENSHELL_PROVIDER` を指定するとベースポリシー側の他 LLM 一括許可を抑止し、指定 Provider のみに通信を限定します。
   - Web UI を持つエージェント（`dsh`: `4000`, `openclaw`: `18789`）は `EXPOSE_WEB=1`（`--expose`）により `http://default--<sandbox>.openshell.localhost:<port>/` としてホストから直接参照できます。
3. **ホスト動作 Control Panel & メータリング (`control-panel/`)**:
   - `make control` でホスト上（`127.0.0.1:8000`）に起動し、`openshell policy update` / `policy set` による緊急キルスイッチ・TTL 一時許可、`GET /api/openshell/denied` による OCSF 遮断ログ表示を行います。
   - FreeHand の `journal.jsonl`（`kind == "model_call"` の数値項目のみ）を `POST /api/telemetry/freehand` および `FREEHAND_JOURNAL_PATH` から取り込み、`SESSION_COST_BUDGET_USD` / `SESSION_TOKEN_BUDGET`（`cost_usd: null` 時のトークン上限評価を含む）と `AUTO_KILLSWITCH_ON_BUDGET=true` による自動キルスイッチ、Prometheus `GET /metrics`（既定無認証、`METRICS_REQUIRE_AUTH=true` で認証必須化可）を提供します。
4. **ワークスペース事後監査 (`bin/audit-workspace.py`)**:
   - セッション終了後の `workspace/` に対し、非サンプル `.git/hooks`、危険な `.git/config`、生シークレット漏洩を検査します。

---

## 🚀 クイックスタート

### 前提
- Docker Engine
- [NVIDIA OpenShell CLI / Gateway](https://github.com/NVIDIA/OpenShell)（`0.1.11` 以上、`openshell status` が Connected であること）
- `uv`（Python ツール・テスト実行用）

### 主なコマンド
```bash
# インタラクティブ CLI ランチャーを起動
make menu

# OpenShell サンドボックスでエージェントを起動
make openshell-run AGENT=freehand
# Web UI 公開 (--expose) や GPU パススルー、dev プロファイルを併用する場合
EXPOSE_WEB=1 USE_GPU=1 POLICY_PROFILE=dev make openshell-run AGENT=dsh

# Control Panel をホスト上で起動 (http://127.0.0.1:8000/)
make control

# 検証済み軽量 CLI イメージのビルド & SBOM 抽出
make build-verified AGENT=freehand PROFILE=minimal

# OpenShell ポリシー・Gateway 設定の静的検証 / 実機 E2E 検証
make openshell-validate
make openshell-verify-e2e

# ワークスペース事後監査 / ユニットテスト / Lint
make audit-workspace
make test-unit
make lint
```

Gateway 設定例は [openshell/gateway.toml.example](openshell/gateway.toml.example)（Schema Version 2）を参照してください。

---

## ライセンス
本プロジェクトは [MIT License](LICENSE) の下で公開されています。
