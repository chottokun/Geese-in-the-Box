#!/bin/bash
# ==========================================================
# NVIDIA OpenShell 0.1.11 Provider 一括セットアップスクリプト
# ==========================================================
# 1. openshell/providers/*.yaml を lint → import --global (または update)
# 2. ホスト環境変数に存在する API キーだけを bare key 形式 (--credential ENV_VAR) で登録
#    (生の API キーをコマンド引数やログへ一切出力しない)
# ==========================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROVIDERS_DIR="${SCRIPT_DIR}/providers"

DRY_RUN="${DRY_RUN:-0}"
LOCAL_ONLY=0

usage() {
    cat <<'EOF'
使い方: setup-providers.sh [オプション]

オプション:
  --dry-run      実際の登録を行わず実行予定コマンドのみ表示
  --local-only   商用 API をスキップし local-openai のみセットアップ
  -h, --help     このヘルプを表示
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --local-only)
            LOCAL_ONLY=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "エラー: 不明なオプション '$1'" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [ "${DRY_RUN}" != "1" ] && ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    exit 1
fi

run_cmd() {
    if [ "${DRY_RUN}" = "1" ]; then
        printf '[dry-run]'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

echo "=== [1/2] Provider Profile の lint & import ==="
for profile_file in "${PROVIDERS_DIR}"/*.yaml; do
    [ -e "$profile_file" ] || continue
    base_name="$(basename "$profile_file")"
    if [ "${LOCAL_ONLY}" -eq 1 ] && [ "$base_name" != "local-openai.yaml" ]; then
        continue
    fi
    run_cmd openshell provider profile lint -f "$profile_file"
    if [ "${DRY_RUN}" = "1" ]; then
        run_cmd openshell provider profile import -f "$profile_file" --global
    else
        profile_id="$(basename "$profile_file" .yaml)"
        if openshell provider profile list --global 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$profile_id"; then
            echo "[OK] ${profile_id}: プロファイル登録済みです。"
        else
            openshell provider profile import -f "$profile_file" --global
        fi
    fi
done

echo "=== [2/2] 環境変数からの Provider 登録 (bare key 形式) ==="
register_provider_if_env_set() {
    local prov_name="$1"
    local prov_type="$2"
    local env_var="$3"
    local val="${!env_var:-}"

    if [ -z "$val" ]; then
        echo "[SKIP] ${prov_name}: 環境変数 ${env_var} が未設定のためスキップします。"
        return 0
    fi

    if [ "${DRY_RUN}" = "1" ]; then
        run_cmd openshell provider create --name "$prov_name" --type "$prov_type" --credential "$env_var"
    else
        if openshell provider list 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$prov_name"; then
            echo "[OK] ${prov_name}: 既に登録済みです。"
        else
            openshell provider create --name "$prov_name" --type "$prov_type" --credential "$env_var"
            echo "[OK] ${prov_name}: bare key (${env_var}) で登録しました。"
        fi
    fi
}

if [ "${LOCAL_ONLY}" -eq 0 ]; then
    register_provider_if_env_set "openai" "openai" "OPENAI_API_KEY"
    register_provider_if_env_set "anthropic" "anthropic" "ANTHROPIC_API_KEY"
    register_provider_if_env_set "gemini" "gemini" "GEMINI_API_KEY"
    register_provider_if_env_set "openrouter" "openrouter" "OPENROUTER_API_KEY"
fi

if [ -n "${LOCAL_LLM_API_KEY:-}" ]; then
    register_provider_if_env_set "local-openai" "local-openai" "LOCAL_LLM_API_KEY"
else
    echo "[INFO] local-openai を登録する場合は LOCAL_LLM_API_KEY=ollama 等を設定して再実行してください。"
fi

echo "=== Provider セットアップ完了 ==="
