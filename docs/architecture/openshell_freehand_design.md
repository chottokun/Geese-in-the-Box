---
type: "architecture"
title: "FreeHand 対応・NVIDIA OpenShell 移行・統合可観測性設計"
description: "Geese-in-the-Box における FreeHand ハーネス対応、ビルド時セキュリティ検証、OpenShell v0.1.x 宣言的ポリシー、統合制御・テレメトリ基盤の設計と批判的レビュー"
status: "experimental"
tags: ["openshell", "freehand", "opentelemetry", "security", "observability"]
---

# FreeHand 対応・NVIDIA OpenShell 移行・統合可観測性設計

## 1. 設計の狙い

[Microsoft FreeHand](https://github.com/microsoft/FreeHand) は「約 200 語のランタイム記述・単一の bash ツール・自己編集コンテキスト・メーター」のみをモデルへ渡し、サンドボックスや事前承認を外側の実行環境へ委ねる設計です。本拡張では、Geese-in-the-Box に FreeHand を組み込むと同時に、以下の 4 点を段階的に導入しています。

1. **ビルド時セキュリティ検証＋事前ライブラリ同梱 (`bin/build-verified-image.sh`, `docker/Dockerfile.freehand`)**
   - `EXTRA_APT_PACKAGES` / `EXTRA_PIP_PACKAGES` で必要なライブラリをビルド時に同梱し、`pip-audit`・`/opt/sbom/python-packages.json`・（導入環境では）Trivy による脆弱性検査およびイメージダイジェスト記録を実施します。
   - これにより、**実行時は PyPI / apt への外部通信を一切許可しない厳格ポリシーのまま**、任意の作業環境を安全に持ち込めます。
2. **NVIDIA OpenShell v0.1.x 向け宣言的ポリシー (`openshell/`)**
   - `openshell/policies/freehand-default.yaml`（LLM API のみ許可）と `freehand-dev.yaml`（GitHub / PyPI 読み取り専用許可）を提供し、`openshell/validate-policy.py` で CI 時にワイルドカード許可・root 実行・危険な書き込みパス・生シークレット混入を機械的に検査します。
   - OpenShell v0.1.x では旧 `inference.local` ルートが廃止されているため、各プロバイダのネイティブエンドポイントに対する L7 ルール＋`openshell sandbox provider attach` による境界クレデンシャル注入を前提としています。
   - GUI（noVNC）が必要な場合は、`openshell/run-freehand.sh` に `GUI=1` を渡すことで `--forward 6085`（または `openshell service expose`）経由で Nginx なしにオンデマンド接続できます。
3. **制御バックエンドの抽象化 (`control-panel/app/backend.py`)**
   - `CONTROL_BACKEND=squid|openshell|hybrid` で Squid と OpenShell の制御を同一 API（キルスイッチ・恒久／TTL 一時許可）から操作できるようにしました。
   - 外部監視（Grafana Alerting / Alertmanager 等）からの異常検知通知で自動キルスイッチを発動できる `POST /api/alerts/webhook` も備えています。
4. **実用ダッシュボード＋標準観測プロトコル (`control-panel/app/telemetry.py`, `bin/freehand-otel-bridge.py`)**
   - FreeHand 本体はテレメトリを送信しないため、`bin/freehand-otel-bridge.py` がローカルの `journal.jsonl` からトークン・キャッシュヒット率・コスト・経過時間のみを抽出（プロンプト本文・コマンド出力・API キーらしき文字列は除外）し、OTLP/HTTP（OpenShell Agent Trace Relay または外部 Collector）と Control Panel の双方へ転送します。
   - Control Panel 自体が実用的なテレメトリタブ（OCSF 遮断一覧＋15分一時許可、FreeHand ターンメーター、予算ガード）を備えつつ、`GET /metrics` で Prometheus 形式を公開するため、必要に応じて Grafana へそのまま接続できます。

## 2. 批判的レビュー（限界とトレードオフ）

- **Docker+Squid モードでの API キー露出**: 現行の `docker-compose.yml` 経路では環境変数経由で API キーがコンテナ内に入ります。`config/freehand/config.json.example` で `shell_environment_policy.ignore_default_excludes: false` を推奨していますが、真のシークレット境界隔離が必要な用途では OpenShell モード（Provider 境界注入）を使用してください。
- **FreeHand のモデル依存性**: FreeHand はフロンティアモデル前提の設計であり、小型ローカルモデルでは既存ハーネス（Goose / OpenCode / Hermes）のほうが安定します。ローカル LLM 実験では既存エージェントと使い分ける前提です。
- **ワークスペース経由の持ち出し・`.git/hooks` リスク**: OpenShell + Landlock でも、`/workspace` 自体への書き込みや許可済み LLM API 経由のプロンプト持ち出しは防げません。作業後のホスト側レビューは引き続き必須です。
- **`FREEHAND_HOME` の分離**: `FREEHAND_HOME` をホストの `~/.freehand` と共有すると設定フック（`config.json`）経由でホスト侵害につながるため、必ずサンドボックス専用ボリュームに分離しています。
