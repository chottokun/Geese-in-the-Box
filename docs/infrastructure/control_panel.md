---
type: "infrastructure"
title: "Control Panel 設計と OpenShell 連携"
description: "ホスト側で動作する OpenShell 専任 Control Panel の制御 API・キルスイッチ・TTL 一時許可設計"
status: "stable"
tags: ["control-panel", "openshell", "killswitch", "fastapi"]
---

# Control Panel 設計と OpenShell 連携

Geese-in-the-Box v2 の Control Panel は、Docker ソケット（`/var/run/docker.sock`）をマウントするコンテナ構成を廃止し、ホスト側で軽量に動作する OpenShell 専任の FastAPI アプリケーション（`make control`）へ整理されています。

## 主な機能とエンドポイント
- **緊急キルスイッチ (`POST /api/killswitch/block`, `POST /api/killswitch/unblock`)**: `OpenShellBackend` を通じて対象サンドボックスのネットワーク許可を一括遮断／解除します。`OPENSHELL_BASE_POLICY` 未指定時も、`openshell/run-agent.sh` が保存する `data/last-policy-<sandbox>.yaml` から `filesystem_policy` を維持した遮断と元ポリシー復元を行います。
- **恒久・一時ホワイトリスト (`POST /api/whitelist`, `POST /api/whitelist/temporary`, `DELETE /api/whitelist/{domain}`)**:
  - 許可時は `openshell policy update <sandbox> --rule-name cp_<domain> ... --wait` を発行します。
  - TTL 期限切れ（`temp_whitelist.py` のバックグラウンド監視）および手動削除時は、対称に `--remove-rule cp_<domain> --wait` を発行してルールを確実に撤去します。
- **OpenShell 遮断ログ表示 (`GET /api/openshell/denied`)**: `openshell logs <sandbox> --source sandbox` のテキスト OCSF 出力を `control-panel/app/ocsf_parser.py` で構造化し、UI の「OpenShell / テレメトリ」タブからワンクリックで 15 分一時許可を実行できます。
- **操作監査ログ (`GET /api/audit/operations`)**: すべての手動・自動制御操作を `control-panel-audit.json` に記録します。

## 認証・バインド設定
- 既定は `127.0.0.1` ローカルバインド、データ／ログ保存先はリポジトリ内 `./data`・`./logs`（`DATA_DIR` / `LOGS_DIR` で上書き可）です。
- `CONTROL_PANEL_PASSWORD` を設定すると、管理 API および UI へセッション Cookie 認証が有効化されます。

## 運用上の注意点
- `CONTROL_PANEL_PASSWORD` 未設定時は認証が自動的に無効化されます。`CONTROL_HOST=0.0.0.0` 等でローカルホスト外へバインドする場合は、**必ず `CONTROL_PANEL_PASSWORD` を設定してください**。
- `GET /api/status` および `GET /api/logs` は v1 互換のために残存しているエンドポイントであり、v2 環境では空データを返します。v2 の遮断ログ確認には `GET /api/openshell/denied` を使用してください。
