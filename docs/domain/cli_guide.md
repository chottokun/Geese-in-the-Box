---
type: "domain"
title: "CLI コマンド・運用ガイド"
description: "Geese-in-the-Box v2 の Makefile ターゲット・OpenShell 起動・検証付きビルド・事後監査の使い方"
status: "stable"
tags: ["cli", "makefile", "openshell", "operations"]
---

# CLI コマンド・運用ガイド

## 基本コマンド一覧 (`Makefile`)

| コマンド | 用途 |
| :--- | :--- |
| `make menu` | インタラクティブ CLI ランチャー（`bin/launcher.py`）の起動 |
| `make openshell-run AGENT=<name>` | 指定エージェントを OpenShell サンドボックスで起動（既定: `freehand`） |
| `make openshell-setup-providers` | Provider Profile のインポートとホスト環境変数キーの境界登録 |
| `make openshell-validate` | OpenShell ポリシー（静的・動的生成 12 パターン）と Gateway 設定の検証 |
| `make openshell-verify-e2e` | 実機 OpenShell Gateway 接続下での E2E 隔離検証（`openshell/verify-e2e.sh`） |
| `make build-verified AGENT=<name> PROFILE=<name>` | プロファイル指定の検証済みイメージビルド（SBOM / `pip-audit` / Trivy / ダイジェスト出力） |
| `make control` | ホスト側で Control Panel（`uvicorn`）を起動 |
| `make audit-workspace` | セッション後のワークスペース事後監査（`.git/hooks`, `.git/config`, シークレット漏洩） |
| `make check-updates` / `make apply-updates` | 各エージェントの上流バージョン確認・Dockerfile への反映 |
| `make test-unit` / `make lint` | ユニットテスト（`pytest`）および静的解析（`ruff`）の実行 |

## OpenShell 実行オプション
`openshell/run-agent.sh`（または `make openshell-run`）は以下の環境変数に対応しています。

```bash
# GPU パススルー有効化
USE_GPU=1 make openshell-run AGENT=freehand

# ループバック Web UI 公開 (http://default--<sandbox>.openshell.localhost:<port>/)
EXPOSE_WEB=1 make openshell-run AGENT=dsh

# 開発プロファイル指定 + コマンド確認のみ (DRY_RUN)
DRY_RUN=1 POLICY_PROFILE=dev make openshell-run AGENT=goose

# 終了時のワークスペース事後監査をスキップする場合
SKIP_AUDIT=1 make openshell-run AGENT=freehand
```

## Provider 境界注入の事前準備と一括セットアップ
OpenShell 0.1.11 で商用 API（OpenAI / Anthropic / Gemini / OpenRouter）やローカル OpenAI 互換 LLM（`local-openai`）を境界注入で利用するには、`openshell/providers/*.yaml` を一括インポート・登録します（ホスト環境変数に設定済みのキーのみ bare key 形式で登録され、生キーはコマンド引数へ出力されません）。

```bash
# 全プロファイルの lint → import --global → 環境変数キーの bare key 登録
make openshell-setup-providers

# 商用 API を使わずローカル閉域のみで動かす場合
LOCAL_LLM_API_KEY=ollama make openshell-setup-providers
OPENSHELL_PROVIDER=local-openai make openshell-run AGENT=freehand

# 商用 API（例: OpenAI）を使う場合（OPENSHELL_PROVIDER 指定時はベースポリシー側の他 LLM 許可を抑止）
OPENSHELL_PROVIDER=openai make openshell-run AGENT=freehand
```
