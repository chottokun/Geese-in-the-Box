.PHONY: build rebuild recreate clean-all up-proxy down test test-unit test-smoke session serve gui logs reload block-all unblock audit-denied audit-summary export-workspace clean help watch watch-webhook log-rotate audit-ingress report report-json report-watch audit-history control build-opencode run-opencode run-opencode-gui build-openclaw run-openclaw run-openclaw-gui stop-openclaw stop-openclaw-gui build-dsh run-dsh run-dsh-gui upgrade-dsh build-hermes run-hermes run-hermes-gui upgrade-hermes build-freehand build-freehand-verified run-freehand run-freehand-gui upgrade-freehand openshell-validate openshell-run openshell-run-freehand openshell-run-freehand-gui openshell-verify-e2e audit-workspace upgrade-goose upgrade-opencode upgrade-openclaw upgrade-all check-updates apply-updates pull menu


# ==========================================
# Geese-in-the-Box (Docker 隔離 & 通信制御)
# ==========================================

-include .env

# GPU 利用オプション (USE_GPU=1 または .env の USE_GPU=true で GPU を有効化、デフォルトは CPU のみ)
USE_GPU ?= 0
ifeq ($(filter 1 true TRUE,$(USE_GPU)),)
	COMPOSE_FILES := -f docker-compose.yml
else
	COMPOSE_FILES := -f docker-compose.yml -f docker-compose.gpu.yml
endif
DOCKER_COMPOSE := docker compose $(COMPOSE_FILES)

# コンテナ終了時の自動破棄フラグ (デフォルト: RM=1 で --rm を付与。RM=0 でコンテナを残して継続可能)
RM ?= 1
ifeq ($(filter 0 false FALSE,$(RM)),)
	RM_FLAG := --rm
else
	RM_FLAG :=
endif

# ヘルプ一覧の表示
help:
	@echo "=========================================================="
	@echo " Geese-in-the-Box 使い方"
	@echo "=========================================================="
	@echo " [初期設定・基本操作]"
	@echo "   make menu            : インタラクティブ CLI ランチャーの起動"
	@echo "   make build           : コンテナイメージのビルド"
	@echo "   make rebuild         : キャッシュなしでイメージを完全再ビルド"
	@echo "   make recreate        : コンテナを破棄してイメージから強制再作成・再起動"
	@echo "   make down            : 全コンテナの停止・破棄"
	@echo "   make clean-all       : 全コンテナ・孤立コンテナ・全ボリュームの完全破棄"
	@echo "   make test            : 通信遮断テストの実行"
	@echo "   make control         : 統合コントロールパネルの起動 (http://localhost:6080/control/)"
	@echo ""
	@echo " [実行オプション]"
	@echo "   USE_GPU=1 make <cmd> : NVIDIA GPU パススルーを有効化 (例: USE_GPU=1 make session)"
	@echo "   RM=0 make <cmd>      : コンテナ終了時に破棄せず保持 (次回変更を継続可能, デフォルト: RM=1 で --rm)"
	@echo ""
	@echo " [Goose 操作]"
	@echo "   make session         : Goose CLI 対話セッションの起動 (ターミナル)"
	@echo "   make gui             : Goose GUI デスクトップ環境の起動 (http://localhost:6080/vnc.html)"
	@echo "   make serve           : Goose Desktop 向け ACP サーバー起動"
	@echo "   make upgrade-goose   : Goose のアップグレード"
	@echo ""
	@echo " [OpenCode 操作]"
	@echo "   make build-opencode  : OpenCode コンテナのビルド"
	@echo "   make run-opencode    : OpenCode 対話セッションの起動 (ターミナル)"
	@echo "   make run-opencode-gui: OpenCode GUI デスクトップ環境の起動 (http://localhost:6081/vnc.html)"
	@echo "   make upgrade-opencode: OpenCode のアップグレード"
	@echo ""
	@echo " [OpenClaw 操作]"
	@echo "   make build-openclaw  : OpenClaw コンテナのビルド"
	@echo "   make run-openclaw    : OpenClaw 対話セッションの起動 (ターミナル)"
	@echo "   make run-openclaw-gui: OpenClaw GUI デスクトップ環境の起動 (http://localhost:6082/vnc.html)"
	@echo "   make stop-openclaw   : OpenClaw コンテナの停止"
	@echo "   make upgrade-openclaw: OpenClaw のアップグレード"
	@echo ""
	@echo " [DeepSeek Harness (dsh) 操作]"
	@echo "   make build-dsh       : dsh コンテナのビルド"
	@echo "   make run-dsh         : dsh 対話セッションの起動 (ターミナル)"
	@echo "   make run-dsh-gui     : dsh GUI デスクトップ環境の起動 (http://localhost:6083/vnc.html)"
	@echo "   make upgrade-dsh     : dsh のアップグレード"
	@echo ""
	@echo " [Hermes 操作]"
	@echo "   make build-hermes    : Hermes コンテナのビルド"
	@echo "   make run-hermes      : Hermes 対話セッションの起動 (ターミナル)"
	@echo "   make run-hermes-gui  : Hermes GUI デスクトップ環境の起動 (http://localhost:6084/vnc.html)"
	@echo "   make upgrade-hermes  : Hermes のアップグレード"
	@echo ""
	@echo " [FreeHand / OpenShell 操作]"
	@echo "   make build-freehand          : FreeHand コンテナのビルド"
	@echo "   make build-freehand-verified : FreeHand の検証・SBOM付きビルド"
	@echo "   make run-freehand            : FreeHand 対話セッション起動 (Docker+Squid)"
	@echo "   make run-freehand-gui        : FreeHand GUI 起動 (http://localhost:6085/vnc.html)"
	@echo "   make openshell-validate      : OpenShell ポリシー YAML の静的セキュリティ検証"
	@echo "   make openshell-run-freehand  : OpenShell 経由で FreeHand 起動 (シークレット境界隔離)"
	@echo ""
	@echo " [一括アップグレード・更新確認・イメージ取得]"
	@echo "   make check-updates   : 各エージェントの上流最新バージョンを確認"
	@echo "   make apply-updates   : 更新可能なエージェントバージョンを一括反映"
	@echo "   make pull            : GHCR からビルド済みエージェントイメージを取得"
	@echo "   make upgrade-all     : 全エージェントイメージのアップグレード"
	@echo "=========================================================="

# コンテナイメージのビルド
build:
	$(DOCKER_COMPOSE) build

# キャッシュなし完全再ビルド
rebuild:
	$(DOCKER_COMPOSE) build --no-cache

# コンテナの破棄と強制再作成・再起動
recreate: down
	$(DOCKER_COMPOSE) up -d --force-recreate

# コンテナ・孤立コンテナ・全ボリュームの完全破棄（初期化）
clean-all:
	$(DOCKER_COMPOSE) down -v --remove-orphans
	@echo "全コンテナとボリュームを完全に破棄・初期化しました。"

# プロキシコンテナ・コントロールパネル・Dozzleおよび監視自動集計の起動（バックグラウンド）
up-proxy:
	$(DOCKER_COMPOSE) up -d egress-proxy ingress-proxy report-watcher control-panel dozzle

# インタラクティブ CLI ランチャーの起動 (TUI メニュー)
menu:
	uv run --with questionary --with rich python bin/launcher.py

# 統合コントロールパネル Web UI (http://localhost:6080/control/)
control: up-proxy
	@echo "=========================================================="
	@echo " 🎛️ Geese-in-the-Box 統合コントロールパネル"
	@echo " ブラウザで以下の URL を開いてください:"
	@echo " 👉 http://localhost:6080/control/"
	@echo "=========================================================="

# コントロールパネルのユニットテスト実行 (uv / pytest)
test-unit:
	uv run --with pytest --with pytest-asyncio --with httpx --with fastapi --with pyyaml pytest tests/

# スモークテストの実行 (全エージェント起動検証)
test-smoke: build build-opencode build-openclaw
	./bin/test-all-agents.sh


# コードの静的解析 (uv / ruff)
lint:
	uv run --with ruff ruff check .

# 全コンテナの停止
down:
	$(DOCKER_COMPOSE) down

# 通信遮断テストの実行 (L3/L4 内部隔離 & L7 Squid 制御)
test: up-proxy
	$(DOCKER_COMPOSE) run $(RM_FLAG) goose-agent /bin/test-egress.sh
	@echo "=== [監査ログ構造検証 (ホスト側)] ==="
	@docker compose exec -T egress-proxy cat /var/log/squid/access.json 2>/dev/null | tail -n 20 | grep -q "user_agent" && echo "  -> OK: 監査ログの JSON 構造 (user_agent 等) が正常に記録されています" || (echo "  -> FAIL: 監査ログに user_agent フィールドが見つかりません" && exit 1)


# Goose CLI 対話セッションの起動 (AGENTS.md / ルール自動読み込み)
session: up-proxy
	$(DOCKER_COMPOSE) run $(RM_FLAG) goose-agent /bin/start-goose.sh

# Goose のアップグレード
upgrade-goose:
	$(DOCKER_COMPOSE) build --no-cache goose-agent

# OpenCode コンテナのビルド
build-opencode:
	$(DOCKER_COMPOSE) --profile opencode build opencode

# OpenCode のアップグレード
upgrade-opencode:
	$(DOCKER_COMPOSE) --profile opencode build --no-cache opencode

# OpenCode 対話セッションの起動 (TUI モード)
run-opencode: up-proxy
	$(DOCKER_COMPOSE) --profile opencode run $(RM_FLAG) opencode opencode

# OpenCode GUI デスクトップ環境の起動 (Xfce4 + noVNC: http://localhost:6081/vnc.html)
run-opencode-gui: up-proxy
	@docker rm -f opencode-agent 2>/dev/null || true
	@echo "=========================================================="
	@echo " OpenCode GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 http://localhost:6081/vnc.html"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) --profile opencode run $(RM_FLAG) --name opencode-agent opencode /bin/start-opencode-desktop.sh

# OpenClaw コンテナのビルド
build-openclaw:
	$(DOCKER_COMPOSE) --profile openclaw build openclaw

# OpenClaw のアップグレード
upgrade-openclaw:
	$(DOCKER_COMPOSE) --profile openclaw build --no-cache openclaw

# OpenClaw 対話セッションの起動 (TUI モード)
run-openclaw: up-proxy
	$(DOCKER_COMPOSE) --profile openclaw run $(RM_FLAG) openclaw /bin/start-openclaw.sh

# OpenClaw GUI デスクトップ環境の起動
run-openclaw-gui: up-proxy
	@echo "=========================================================="
	@echo " OpenClaw GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 noVNC 起動 (ポート 6082)"
	@echo " 👉 OpenClaw UI 起動 (ポート 18789)"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) --profile openclaw run $(RM_FLAG) --name openclaw-agent openclaw /bin/start-openclaw-desktop.sh

# OpenClaw コンテナの停止
stop-openclaw stop-openclaw-gui:
	$(DOCKER_COMPOSE) --profile openclaw stop openclaw
	@docker rm -f openclaw-agent 2>/dev/null || true

# DeepSeek Harness (dsh) コンテナのビルド
build-dsh:
	$(DOCKER_COMPOSE) --profile dsh build dsh

# DeepSeek Harness (dsh) 対話セッションの起動 (TUI モード)
run-dsh: up-proxy
	$(DOCKER_COMPOSE) --profile dsh run $(RM_FLAG) dsh dsh

# DeepSeek Harness (dsh) GUI デスクトップ環境の起動
run-dsh-gui: up-proxy
	@echo "=========================================================="
	@echo " dsh GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 http://localhost:6083/vnc.html"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) --profile dsh run $(RM_FLAG) --name dsh-agent dsh /bin/start-dsh-desktop.sh

# DeepSeek Harness (dsh) のアップグレード
upgrade-dsh:
	$(DOCKER_COMPOSE) --profile dsh build --no-cache dsh

# Hermes コンテナのビルド
build-hermes:
	$(DOCKER_COMPOSE) --profile hermes build hermes

# Hermes 対話セッションの起動 (TUI モード)
run-hermes: up-proxy
	$(DOCKER_COMPOSE) --profile hermes run $(RM_FLAG) hermes /home/sandboxuser/.local/bin/hermes

# Hermes GUI デスクトップ環境の起動
run-hermes-gui: up-proxy
	@echo "=========================================================="
	@echo " Hermes GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 http://localhost:6084/vnc.html"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) --profile hermes run $(RM_FLAG) --name hermes-agent hermes /bin/start-hermes-desktop.sh

# Hermes のアップグレード
upgrade-hermes:
	$(DOCKER_COMPOSE) --profile hermes build --no-cache hermes


# FreeHand コンテナのビルド
build-freehand:
	$(DOCKER_COMPOSE) --profile freehand build freehand

# FreeHand ビルド時セキュリティ検証・SBOM付きビルド
build-freehand-verified:
	./bin/build-verified-image.sh freehand

# FreeHand 対話セッションの起動 (CLI モード)
run-freehand: up-proxy
	$(DOCKER_COMPOSE) --profile freehand run $(RM_FLAG) freehand freehand

# FreeHand GUI デスクトップ環境の起動 (Xfce4 + noVNC: http://localhost:6085/vnc.html)
run-freehand-gui: up-proxy
	@echo "=========================================================="
	@echo " FreeHand GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 http://localhost:6085/vnc.html"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) --profile freehand run $(RM_FLAG) --name freehand-agent freehand /bin/start-freehand-desktop.sh

# FreeHand のアップグレード
upgrade-freehand:
	$(DOCKER_COMPOSE) --profile freehand build --no-cache freehand

# OpenShell ポリシー静的セキュリティ検証 (静的ファイル + 全6エージェント動的生成24パターン)
openshell-validate:
	uv run --with pyyaml python openshell/validate-policy.py
	uv run --with pyyaml python openshell/render-policy.py --validate-all

# OpenShell 統一ランチャー (例: make openshell-run AGENT=goose GUI=1 USE_GPU=1)
AGENT ?= freehand
openshell-run:
	./openshell/run-agent.sh $(AGENT)

# OpenShell 経由で FreeHand を起動 (CLI)
openshell-run-freehand:
	./openshell/run-freehand.sh

# OpenShell 経由で FreeHand を起動 (noVNC GUI)
openshell-run-freehand-gui:
	GUI=1 ./openshell/run-freehand.sh

# OpenShell 実機 E2E 検証
openshell-verify-e2e:
	./openshell/verify-e2e.sh

# セッション後のワークスペース安全監査 (.git/hooks, .git/config, シークレット漏洩)
audit-workspace:
	uv run python bin/audit-workspace.py workspace

# 全エージェントイメージの一括アップグレード
upgrade-all: upgrade-goose upgrade-opencode upgrade-openclaw upgrade-dsh upgrade-hermes upgrade-freehand

# エージェント上流バージョンの確認
check-updates:
	uv run python bin/check-agent-updates.py

# エージェント最新バージョンの設定反映
apply-updates:
	uv run python bin/check-agent-updates.py --apply

# GHCR からビルド済みイメージを取得
pull:
	$(DOCKER_COMPOSE) --profile opencode --profile openclaw --profile dsh --profile hermes pull

# Goose Desktop 向け ACP サーバー起動 (ポート 3284)
serve: up-proxy
	$(DOCKER_COMPOSE) run $(RM_FLAG) -p 127.0.0.1:3284:3284 goose-agent goose serve --host 0.0.0.0 --port 3284

# GUI デスクトップ環境の起動 (Xfce4 + noVNC: http://localhost:6080/vnc.html)
gui:
	@echo "=========================================================="
	@echo " GUI デスクトップ環境を起動しています..."
	@echo " 起動後、ブラウザで以下を開いてください:"
	@echo " 👉 http://localhost:6080/vnc.html"
	@echo "=========================================================="
	$(DOCKER_COMPOSE) up -d

# ==========================================
# 監査ログ・モニタリング
# ==========================================

# JSON 構造化監査ログのリアルタイム表示
logs:
	docker compose exec egress-proxy tail -f /var/log/squid/access.json

# 遮断された通信 (DENIED) のみ一覧表示
audit-denied:
	@docker compose exec -T egress-proxy cat /var/log/squid/access.json 2>/dev/null | jq -r 'select(.squid_status | test("DENIED")) | [.time, .client, .method, .domain, .url] | @tsv' || echo "ログがまだありません"

# 宛先ドメイン別アクセス集計トップ10
audit-summary:
	@./bin/audit-tools.sh domains

# 不正・拒否通信サマリー
audit-violations:
	@./bin/audit-tools.sh violations

# リアルタイムアラート監視の起動
watch:
	@./bin/watch-alerts.sh

# Webhook 付きアラート監視（環境変数 ALERT_WEBHOOK_URL を設定）
watch-webhook:
	@ALERT_WEBHOOK_URL=$(ALERT_WEBHOOK_URL) ./bin/watch-alerts.sh

# 監査ログのローテーション（古いログを日付付きで保存）
log-rotate:
	@TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	for f in logs/squid/access.json logs/squid/access.log; do \
		if [ -f "$$f" ]; then \
			cp "$$f" "$$f.$$TIMESTAMP"; \
			truncate -s 0 "$$f"; \
		fi; \
	done; \
	docker compose exec egress-proxy squid -k rotate 2>/dev/null || true; \
	echo "ログをローテーションしました ($$TIMESTAMP)"

# Ingress 接続履歴の表示
audit-ingress:
	@cat logs/nginx/ingress.json 2>/dev/null | jq -r '[.time, .remote_addr, .method, .uri, .status, .user_agent] | @tsv' | tail -20 || echo "ログがまだありません"

# HTML / JSON / Markdown 監査レポートの一括生成
report:
	@mkdir -p logs/report/api
	@chmod -R a+r logs/ 2>/dev/null || sudo chmod -R a+r logs/ 2>/dev/null || true
	@./bin/generate-report.sh
	@echo "📊 ダッシュボードを生成しました:"
	@echo "   - Web UI:   http://localhost:6080/report/"
	@echo "   - JSON API: logs/report/api/status.json"
	@echo "   - Markdown: logs/report/api/summary.md"

# LLM 向け JSON レポートのみ stdout に出力 (LLMエージェント監視パイプライン用)
report-json:
	@mkdir -p logs/report/api
	@chmod -R a+r logs/ 2>/dev/null || sudo chmod -R a+r logs/ 2>/dev/null || true
	@./bin/generate-report.sh >/dev/null 2>&1
	@cat logs/report/api/status.json

# レポートの自動更新ループ (30秒間隔でバックグラウンドまたはフォアグラウンド実行)
report-watch:
	@echo "レポートの自動更新ループを開始します (30秒間隔 / Ctrl+C で停止)..."
	@while true; do \
		./bin/generate-report.sh >/dev/null 2>&1; \
		echo "$$(date '+%Y-%m-%d %H:%M:%S') - レポートを更新しました"; \
		sleep 30; \
	done

# セッション横断の通信サマリー
audit-history:
	@./bin/session-audit.sh

# ==========================================
# 宛先ドメイン制御 & キルスイッチ
# ==========================================

# ホワイトリストの設定再読み込み（動的反映）
reload:
	docker compose exec egress-proxy squid -k reconfigure

# 緊急キルスイッチ（全拒否 ACL に切り替えて reconfigure）
block-all:
	@if [ ! -f squid/.whitelist.txt.bak ]; then \
		cp squid/whitelist.txt squid/.whitelist.txt.bak; \
	fi
	@echo "# ALL BLOCKED" > squid/whitelist.txt
	@echo "全通信を緊急遮断しました (block-all)"
	@$(MAKE) reload

# キルスイッチ解除（ホワイトリストを復元して reconfigure）
unblock:
	@if [ -f squid/.whitelist.txt.bak ]; then \
		mv squid/.whitelist.txt.bak squid/whitelist.txt; \
		echo "通信遮断を解除しました (unblock)"; \
		$(MAKE) reload; \
	else \
		echo "バックアップファイル (squid/.whitelist.txt.bak) が見つかりません"; \
	fi

# ワークスペース成果物のアーカイブ出力
export-workspace:
	@mkdir -p ./exports
	@FILENAME="exports/workspace_$$(date +%Y%m%d_%H%M%S).tar.gz"; \
	tar -czf "$$FILENAME" -C ./workspace . && \
	echo "成果物をアーカイブしました: $$FILENAME"

# クリーンアップ
clean:
	git clean -fdX workspace/
