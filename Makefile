.PHONY: help menu control openshell-run openshell-validate openshell-verify-e2e openshell-setup-providers build-verified audit-workspace check-updates apply-updates test-unit lint clean

# ==========================================
# Geese-in-the-Box v2 (OpenShell 専任構成)
# ==========================================
# 旧 Docker Compose / Squid / Nginx / noVNC 構成は git tag v1-docker-squid を参照してください。
# ==========================================

-include .env

AGENT ?= freehand
PROFILE ?= minimal
TARGET ?= cli
DRY_RUN ?= 0
USE_GPU ?= 0
EXPOSE_WEB ?= 0
POLICY_PROFILE ?= default
OPENSHELL_PROVIDER ?=
CONTROL_HOST ?= 127.0.0.1
CONTROL_PORT ?= 8000

help:
	@echo "=========================================================="
	@echo " Geese-in-the-Box v2 (OpenShell 専任) 使い方"
	@echo "=========================================================="
	@echo " [起動・制御]"
	@echo "   make menu               : インタラクティブ CLI ランチャーの起動"
	@echo "   make openshell-run      : OpenShell サンドボックスでエージェントを起動 (AGENT=freehand)"
	@echo "   make control            : ホスト側 Control Panel Web UI 起動 (http://$(CONTROL_HOST):$(CONTROL_PORT)/)"
	@echo ""
	@echo " [オプション]"
	@echo "   AGENT=<name>            : 対象エージェント (goose|opencode|openclaw|dsh|hermes|freehand)"
	@echo "   POLICY_PROFILE=default|dev"
	@echo "   OPENSHELL_PROVIDER=<name> : 境界注入プロバイダ (openai|anthropic|gemini|openrouter|local-openai)"
	@echo "   USE_GPU=1               : NVIDIA GPU パススルー有効化"
	@echo "   EXPOSE_WEB=1            : ループバック Web UI 公開 (--expose)"
	@echo ""
	@echo " [ビルド・検証・監査・更新]"
	@echo "   make build-verified     : 検証済み軽量 CLI イメージビルド (AGENT=freehand PROFILE=minimal)"
	@echo "   make openshell-setup-providers: Provider Profile インポート・環境変数キー登録"
	@echo "   make openshell-validate : OpenShell ポリシー・Gateway 設定の静的検証"
	@echo "   make openshell-verify-e2e: OpenShell 実機 E2E 検証の実行"
	@echo "   make audit-workspace    : ワークスペース事後監査の実行"
	@echo "   make check-updates      : 各エージェントの上流最新バージョン確認"
	@echo "   make apply-updates      : 更新可能なエージェントバージョンを一括反映"
	@echo "   make test-unit          : ユニットテストの実行"
	@echo "   make lint               : Ruff 静的解析の実行"
	@echo "=========================================================="

menu:
	uv run --with questionary --with rich python bin/launcher.py

control:
	@echo "=========================================================="
	@echo " 🎛️ Geese-in-the-Box Control Panel (OpenShell 専任)"
	@echo " 👉 http://$(CONTROL_HOST):$(CONTROL_PORT)/"
	@echo "=========================================================="
	uv run --project . uvicorn app.main:app --app-dir control-panel --host "$(CONTROL_HOST)" --port "$(CONTROL_PORT)"

openshell-run:
	USE_GPU="$(USE_GPU)" EXPOSE_WEB="$(EXPOSE_WEB)" POLICY_PROFILE="$(POLICY_PROFILE)" OPENSHELL_PROVIDER="$(OPENSHELL_PROVIDER)" DRY_RUN="$(DRY_RUN)" ./openshell/run-agent.sh "$(AGENT)"

openshell-validate:
	uv run --with pyyaml python openshell/validate-policy.py
	uv run --with pyyaml python openshell/render-policy.py --validate-all

openshell-setup-providers:
	DRY_RUN="$(DRY_RUN)" ./openshell/setup-providers.sh

openshell-verify-e2e:
	./openshell/verify-e2e.sh

build-verified:
	@./bin/build-verified-image.sh $(if $(AGENT),--agent "$(AGENT)",) --profile "$(PROFILE)" --target "$(TARGET)" $(if $(filter 1 true TRUE,$(DRY_RUN)),--dry-run,)

audit-workspace:
	uv run python bin/audit-workspace.py $(or $(WORKSPACE_DIR),workspace)

check-updates:
	uv run python bin/check-agent-updates.py

apply-updates:
	uv run python bin/check-agent-updates.py --apply

test-unit:
	uv run --with pytest --with pytest-asyncio --with httpx --with fastapi --with pyyaml pytest tests/

lint:
	uv run --with ruff ruff check .

clean:
	git clean -fdX workspace/
