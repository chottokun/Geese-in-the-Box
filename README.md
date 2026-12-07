# Geese-in-the-Box v2

[![CI Sandbox & OpenShell Audit Test](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml/badge.svg)](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

[English](README.en.md) | 日本語

## 概要
**Geese-in-the-Box v2** は、複数の CLI 型 AI エージェントを **NVIDIA OpenShell 0.1.11**（Landlock によるファイルシステム制限・L7 ネットワーク制御・Provider 境界注入・OCSF 監査ログ）上で隔離実行するためのサンドボックス構成です。

> [!NOTE]
> 旧 Docker Compose（Squid + Nginx + Dozzle + noVNC 仮想デスクトップ）構成は **`v1-docker-squid`** タグに保存されています。GUI（noVNC）構成が必要な場合は `git checkout v1-docker-squid` を参照してください。

## 利用できるエージェント一覧

すべてのエージェントは GUI 依存を含まない軽量 CLI 単一ステージイメージ（`AS cli`）として提供されます。詳細な比較や Landlock パスは [対応 6 エージェント比較](docs/domain/agents_comparison.md) を参照してください。

| `AGENT` 指定値 | エージェント | 概要 | Web UI (`EXPOSE_WEB=1`) |
| :--- | :--- | :--- | :--- |
| `freehand` | **Microsoft FreeHand** | 最小構成の Python ハーネス（bash 1 本・自己編集コンテキスト・`journal.jsonl` メータリング対応） | `freehand web` 指定時 |
| `goose` | **Goose** | Block 製 CLI エージェント（公式リリースバイナリ・x86_64 / ARM64 対応） | `goose serve` (`3284`) |
| `opencode` | **OpenCode** | Node ベースの OSS コーディングエージェント（`@opencode/cli`） | 任意 |
| `openclaw` | **OpenClaw 2.0** | Node 24 ベースの自律エージェント（Control UI 同梱） | `18789` |
| `dsh` | **DeepSeek Harness (`dsh`)** | Node 24 ベースのエージェントハーネス | `4000` |
| `hermes` | **Hermes Agent** | Nous Research 製 CLI エージェント | なし |

## 対応 LLM プロバイダ（境界注入）

`make openshell-setup-providers` でホスト側の環境変数から OpenShell Provider を登録すると、API キーをサンドボックス外（ホスト境界）に置いたまま各エージェントから利用できます。`OPENSHELL_PROVIDER` 指定時はベースポリシー側の他 LLM 一括許可が抑止され、指定プロバイダのみへ通信が限定されます。

| `OPENSHELL_PROVIDER` 指定値 | 用途 | 参照するホスト環境変数 |
| :--- | :--- | :--- |
| `openai` | OpenAI API | `OPENAI_API_KEY` |
| `anthropic` | Anthropic API | `ANTHROPIC_API_KEY` |
| `gemini` | Google Gemini API | `GEMINI_API_KEY` |
| `openrouter` | OpenRouter API | `OPENROUTER_API_KEY` |
| `local-openai` | Ollama 等のローカル OpenAI 互換 LLM（閉域運用） | `LOCAL_LLM_API_KEY` |

## 主な構成要素
1. **軽量 CLI イメージ (`goose/Dockerfile`, `docker/Dockerfile.*`)**:
   - `./bin/build-verified-image.sh` により、`profiles/*.yaml` に基づくビルド時パッケージ同梱、SBOM（`python-packages.json`）、`pip-audit`、イメージダイジェスト記録を行えます。
2. **OpenShell 0.1.11 ポリシー制御 (`openshell/`)**:
   - `openshell/render-policy.py` が `openshell/agents.yaml` からエージェント別の最小 `read_only` / `read_write` と L7 バイナリ限定ルールを生成し、`openshell/validate-policy.py` および `openshell policy lint` で検証します。
   - 生成ポリシーは `data/last-policy-<sandbox>.yaml` へ保存され、Control Panel のキルスイッチ解除時の復元に利用されます。
   - Web UI を持つエージェント（`dsh`: `4000`, `openclaw`: `18789`）は `EXPOSE_WEB=1`（`--expose`）により `http://default--<sandbox>.openshell.localhost:<port>/` としてホストから参照できます。
3. **ホスト動作 Control Panel & メータリング (`control-panel/`)**:
   - `make control` でホスト上（既定 `127.0.0.1:8000`）に起動し、緊急キルスイッチ、TTL 一時許可、`GET /api/openshell/denied` による OCSF 遮断ログ表示を行います。
   - FreeHand の `journal.jsonl`（`kind == "model_call"` の数値項目のみ）をバックグラウンドで定期監視し、`SESSION_COST_BUDGET_USD` / `SESSION_TOKEN_BUDGET` と `AUTO_KILLSWITCH_ON_BUDGET=true` による自動遮断、Prometheus `GET /metrics`（既定無認証、`METRICS_REQUIRE_AUTH=true` で認証必須化可）を提供します。
4. **ワークスペース事後監査 (`bin/audit-workspace.py`)**:
   - `openshell/run-agent.sh` の終了時に `workspace/` に対して自動実行され、非サンプル `.git/hooks`、危険な `.git/config`、生シークレット漏洩を検査します（`SKIP_AUDIT=1` でスキップ可）。

## クイックスタート

### 前提
- Docker Engine
- [NVIDIA OpenShell CLI / Gateway](https://github.com/NVIDIA/OpenShell)（`0.1.11` 以上、`openshell status` が Connected であること）
- `uv`（Python ツール・テスト実行用）

### 主なコマンド
```bash
# インタラクティブ CLI ランチャーを起動（エージェント・GPU・プロバイダ選択）
make menu

# Provider プロファイルの一括登録（ホスト環境変数の API キーを境界注入）
make openshell-setup-providers

# OpenShell サンドボックスでエージェントを起動
make openshell-run AGENT=freehand

# 商用 API またはローカル LLM プロバイダを指定して起動
OPENSHELL_PROVIDER=openai make openshell-run AGENT=freehand
OPENSHELL_PROVIDER=local-openai make openshell-run AGENT=goose

# Web UI 公開 (--expose)・GPU パススルー・dev プロファイルを併用する場合
EXPOSE_WEB=1 USE_GPU=1 POLICY_PROFILE=dev make openshell-run AGENT=dsh

# Control Panel をホスト上で起動 (http://127.0.0.1:8000/)
make control

# 検証済み軽量 CLI イメージのビルド & SBOM 抽出
make build-verified AGENT=freehand PROFILE=minimal

# OpenShell ポリシー検証 / 実機 E2E 検証 / 事後監査 / テスト / Lint
make openshell-validate
make openshell-verify-e2e
make audit-workspace
make test-unit
make lint
```

Gateway 設定例は [openshell/gateway.toml.example](openshell/gateway.toml.example)（Schema Version 2）を参照してください。

## ドキュメント
詳細な設計・運用手順は [docs/README.md](docs/README.md) にまとめています。

- [対応 6 エージェント比較](docs/domain/agents_comparison.md)
- [CLI コマンド・運用ガイド](docs/domain/cli_guide.md)
- [隔離モデルと多層防御](docs/architecture/isolation_model.md)
- [宣言的 Egress 制御と動的ポリシー更新](docs/architecture/egress_control.md)
- [ワークスペース共有と事後監査](docs/domain/workspace_sharing.md)
- [Control Panel 設計と OpenShell 連携](docs/infrastructure/control_panel.md)
- [可観測性・FreeHand メータリング・予算ガード](docs/infrastructure/observability.md)

## ライセンス
本プロジェクトは [MIT License](LICENSE) の下で公開されています。
