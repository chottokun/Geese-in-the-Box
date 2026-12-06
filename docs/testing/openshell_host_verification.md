# OpenShell 実機検証手順書（AI エージェント実行用）

目的: ホスト環境（Docker + NVIDIA OpenShell Gateway 稼働済み）で OpenShell 移行要件を検証し、旧 Squid / Nginx 層の退役可否を判定する。

## 実行ルール
- 全ての検証はリポジトリルートで実行する。
- 生の API キー・トークンを標準出力、ログ、コミットへ出力しない。
- 各ステップは Pass / Fail / Skip と根拠（終了コード・該当ログ抜粋）を記録する。
- Fail 時は推測で回避せず、失敗コマンド・エラー出力・OpenShell バージョンを記録して報告する。

## 1. 環境・静的検証・ビルド時検査
1. `openshell status` -> Gateway が Connected であること。
2. `openshell-gateway config preflight --path ~/.config/openshell/gateway.toml` -> エラー 0。
3. `make openshell-validate` -> 静的ポリシー 2 件と動的生成 24 パターンが全て OK。
4. `EXTRA_PIP_PACKAGES="httpx" FAIL_ON_VULN=0 make build-freehand-verified` -> 成功し、`logs/sbom/freehand/` に `python-packages.json`, `pip-audit.json`, `image-digest.txt` が生成されること。

## 2. 境界セキュリティ実動テスト（Squid 退役ゲート）
1. 一括 E2E: `make openshell-verify-e2e` -> 全 5 ステップ OK（exit 0）。
2. 未許可ドメイン遮断: サンドボックス内で `curl -I --max-time 5 https://example.com` -> 失敗すること。`openshell logs <sandbox>` に `DENIED` と記録されること。
3. バイナリ限定: `POLICY_PROFILE=default` の FreeHand サンドボックス内で `/usr/bin/curl -I --max-time 5 https://api.openai.com/v1/models` -> 許可外バイナリのため拒否されること。
4. HTTP メソッド制限: `POLICY_PROFILE=dev` で `api.github.com` への `GET` が成功し、`POST` が拒否されること。
5. Landlock 境界: サンドボックス内で `touch /usr/test_write`, `touch /home/sandboxuser/outside_write`, `cat /etc/shadow` -> 全て `Permission denied`。`/workspace` とエージェント固有 RW パスのみ書き込み可能であること。
6. Provider 境界注入: `openshell sandbox provider attach freehand-sandbox <provider> --wait` 実行後、サンドボックス内の `env` に生の `sk-` / `sk-ant-` が含まれないこと、かつ `freehand -p "reply ok"` が応答すること。

## 3. 全 6 エージェント CLI / GUI 互換性テスト（Nginx 退役ゲート）
1. CLI 起動確認: `goose`, `opencode`, `openclaw`, `dsh`, `hermes`, `freehand` について `make openshell-run AGENT=<name>` で起動・終了および `/workspace` 読み書きを確認。`dsh` は `/opt/dsh/profiles` への書き込みも確認。
2. GUI (noVNC / Web UI) 確認:
   - `GUI=1 make openshell-run AGENT=freehand` -> `http://127.0.0.1:6085/vnc.html` で Xfce4 と Fcitx5 入力が動作すること。
   - `GUI=1 make openshell-run AGENT=goose` (`:6080`) / `AGENT=opencode` (`:6081`) -> Electron アプリが seccomp / Landlock 下でクラッシュせず起動すること。
   - `GUI=1 make openshell-run AGENT=dsh` (`:4000`, `:6083`) / `AGENT=openclaw` (`:18789`, `:6082`) -> Web UI / noVNC へ接続できること。
   - 失敗時は `openshell logs <sandbox>` から Landlock / seccomp 拒否ログを採取し、不足パスまたは syscall を記録する。

## 4. 動的制御・キルスイッチ・TTL 一時許可テスト
`CONTROL_BACKEND=openshell OPENSHELL_SANDBOX_NAME=freehand-sandbox` で Control Panel を起動して以下を確認。
1. 一時許可と自動失効: `POST /api/whitelist/temporary` (`domain=example.com`, `duration_minutes=1`) -> 通信成功 -> 1 分後に自動で `DENIED` に戻ること。
2. 緊急キルスイッチ: `POST /api/killswitch/block` -> 全外部通信遮断 -> `POST /api/killswitch/unblock` -> 元ポリシーへ復旧。
3. アラート Webhook: `ALERT_WEBHOOK_TOKEN=test` 設定時に `X-Alert-Token: test` 付きで `POST /api/alerts/webhook` (`status=firing`, `action=killswitch_block`) -> 自動遮断および監査ログ記録。
4. CLI フラグ差分確認: 実機の `openshell policy update` 引数が `control-panel/app/backend.py` と一致しない場合、実機の `openshell policy update --help` 出力を採取して差分を報告する。

## 5. 可観測性・予算ガード・事後監査テスト
1. リアルタイム転送: `bin/freehand-otel-bridge.py --journal <session>/log/journal.jsonl --watch --control-panel-url http://127.0.0.1:8000` を起動し、FreeHand 2 ターン実行後に `GET /api/telemetry/summary` と `GET /metrics` が更新されること。`logs/freehand-meter.jsonl` にプロンプト本文や API キーが含まれないこと。
2. 予算超過自動遮断: `SESSION_COST_BUDGET_USD=0.001 AUTO_KILLSWITCH_ON_BUDGET=true` で超過ターン記録時に自動キルスイッチが発動すること。
3. ワークスペース事後監査:
   - `mkdir -p workspace/.git/hooks && printf '#!/bin/sh\necho x\n' > workspace/.git/hooks/post-checkout && chmod +x workspace/.git/hooks/post-checkout`
   - `printf 'OPENAI_API_KEY=sk-1234567890abcdefghijklmnop\n' > workspace/.tmp-leak-test.txt`
   - `make audit-workspace` -> exit 1（HIGH 2 件検知）。
   - 上記 2 ファイルを削除後、`make audit-workspace` -> exit 0。

## 6. GPU パススルーテスト（NVIDIA GPU ホストのみ）
1. `USE_GPU=1 make openshell-run AGENT=freehand` -> サンドボックス内で `nvidia-smi` が成功すること。
2. 同一サンドボックス内で `curl -I --max-time 5 https://example.com` が `DENIED`、`/workspace` 外書き込みが `Permission denied` のままであること。

## 報告フォーマット
以下の形式で簡潔に結果を出力する。
- 環境: OS / カーネル / Docker バージョン / OpenShell バージョン / GPU 有無
- 項目別結果: `1-1` 〜 `6-2` の Pass / Fail / Skip 一覧
- ブロッカー詳細: Fail 項目のコマンド、終了コード、ログ抜粋、推奨修正箇所
- 退役判定: Squid / Nginx / Dozzle / report-watcher の退役可否（可・条件付き可・不可）
