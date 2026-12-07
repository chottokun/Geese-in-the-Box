---
type: "infrastructure"
title: "可観測性・FreeHand メータリング・予算ガード"
description: "OpenShell OCSF テキストログ、Gateway OTLP 設定、FreeHand model_call 集計、予算自動キルスイッチ、Prometheus /metrics"
status: "stable"
tags: ["observability", "ocsf", "opentelemetry", "prometheus", "freehand"]
---

# 可観測性・FreeHand メータリング・予算ガード

## 1. OpenShell 側の観測性
- **Gateway 設定 (`openshell/gateway.toml.example`)**: OpenShell 0.1.11 の Schema Version 2 に準拠し、OTLP トレース・OCSF ログ・Agent Trace Relay の設定例を提供しています（`openshell-gateway config preflight` 検証済み）。
- **OCSF テキストログ解析 (`control-panel/app/ocsf_parser.py`)**: `openshell logs <sandbox> --source sandbox` の `NET:OPEN` / `NET:REFUSE` 遮断行を正規表現で構造化し、`GET /api/openshell/denied` で提供します。

## 2. FreeHand `model_call` 専用メータリング
`control-panel/app/telemetry.py` は、`POST /api/telemetry/freehand` および `FREEHAND_JOURNAL_PATH`（ファイルまたはディレクトリ指定）から FreeHand の `journal.jsonl` を取り込みます。

- **構造上の機密除外**: `kind == "model_call"` の数値・メタ項目（`ts`, `turn`, `model`, `input_tokens`, `cached_tokens`, `cache_write_tokens`, `output_tokens`, `reasoning_tokens`, `cost_usd`, `latency_s`）のみを抽出し、`reasoning` / `assistant` / `tool_call` / `tool_result` に含まれるプロンプト本文やコマンド出力は一切読み込みません。
- **ローカル LLM 対応**: `cost_usd: null` は `0.0` として安全に処理します。

## 3. 予算・トークン上限による自動キルスイッチ
以下の環境変数を設定すると、上限超過を検知した時点で自動的にキルスイッチが発動します。

- `SESSION_COST_BUDGET_USD`: 累計コスト上限（USD）
- `SESSION_TOKEN_BUDGET`: 累計トークン上限（`input_tokens + output_tokens`。`cost_usd: null` のローカル LLM 環境でも有効）
- `AUTO_KILLSWITCH_ON_BUDGET=true`: 超過時に `OpenShellBackend.block_all()` を自動実行
- `TELEMETRY_WATCH_INTERVAL_SECONDS`（既定 `5.0` 秒）: `FREEHAND_JOURNAL_PATH` 設定時、Control Panel のバックグラウンド監視ループが定期評価するため、ブラウザ UI や Prometheus スクレイプが未接続でも自動遮断が動作します。

## 4. Prometheus `/metrics` エンドポイント
`GET /metrics` で `freehand_model_calls_total`, `freehand_input_tokens_total`, `freehand_output_tokens_total`, `freehand_cost_usd_total`, `freehand_budget_exceeded` 等を Prometheus テキスト形式で公開しています。ローカル限定バインド前提で既定は無認証ですが、`METRICS_REQUIRE_AUTH=true` で認証必須へ切り替え可能です。
