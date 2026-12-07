---
type: "domain"
title: "ワークスペース共有と事後監査"
description: "エージェント作業ディレクトリ (/workspace) の共有ルールと bin/audit-workspace.py によるセッション後検査"
status: "stable"
tags: ["workspace", "audit", "git-hooks", "security"]
---

# ワークスペース共有と事後監査

## 共有境界と残留リスク
ホスト側の `./workspace` はサンドボックス内の `/workspace` に読み書き可能として共有されます。OpenShell の Landlock やネットワーク遮断が正常に機能していても、エージェントが `/workspace` 内に悪意あるコードや設定を書き込むこと自体は防げません。

特にホスト側で `git` コマンドを実行した際に自動発火する以下は要注意です。
- `.git/hooks/` 配下への非サンプル実行フックの追加・改ざん
- `.git/config` 内の `core.hooksPath`, `core.fsmonitor`, `core.sshCommand`, シェルエイリアス（`!...`）の追記
- ワークスペース内のソースやログファイルへの生 API キー・秘密鍵の書き出し

## 自動事後監査 (`make audit-workspace`)
`openshell/run-agent.sh`（`make openshell-run`）はサンドボックス終了時に `bin/audit-workspace.py` を自動実行します（`DRY_RUN=1` または `SKIP_AUDIT=1` 指定時はスキップ）。手動で再検査する場合は以下を実行します。

```bash
make audit-workspace
# JSON 形式で取得する場合
uv run python bin/audit-workspace.py workspace --json
```

HIGH 相当の検出項目（実行可能な非サンプル Git フック、危険な `.git/config`、シークレットパターン）が 1 件以上ある場合は終了コード `1` で失敗します。検出時は内容を確認・除去したうえで、再度 `make audit-workspace` が終了コード `0` になることを確認してください。
