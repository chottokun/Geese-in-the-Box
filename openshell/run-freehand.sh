#!/bin/bash
set -euo pipefail

# ==========================================================
# NVIDIA OpenShell 経由での FreeHand 起動ラッパー
# - デフォルト拒否ポリシー適用
# - Provider アタッチによるクレデンシャル境界注入 (コンテナ内に生キーを持たない)
# - オプション: USE_GPU=1 (--gpu), GUI=1 (--forward 6085), POLICY_PROFILE=default|dev
# ==========================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SANDBOX_NAME="${SANDBOX_NAME:-freehand-sandbox}"
IMAGE_NAME="${FREEHAND_IMAGE:-ghcr.io/chottokun/geese-in-the-box/freehand-agent:latest}"
POLICY_PROFILE="${POLICY_PROFILE:-default}"
POLICY_FILE="${POLICY_FILE:-${SCRIPT_DIR}/policies/freehand-${POLICY_PROFILE}.yaml}"
PROVIDER_NAME="${OPENSHELL_PROVIDER:-}"
USE_GPU="${USE_GPU:-0}"
GUI="${GUI:-0}"
NOVNC_PORT="${FREEHAND_NOVNC_PORT:-6085}"

if ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    echo "インストール手順: https://docs.nvidia.com/openshell/about/installation" >&2
    exit 1
fi

if [ ! -f "${POLICY_FILE}" ]; then
    echo "エラー: ポリシーファイルが見つかりません: ${POLICY_FILE}" >&2
    exit 1
fi

CREATE_ARGS=(
    sandbox create
    --name "${SANDBOX_NAME}"
    --from "${IMAGE_NAME}"
    --policy "${POLICY_FILE}"
)

if [ "${USE_GPU}" = "1" ] || [ "${USE_GPU}" = "true" ]; then
    CREATE_ARGS+=(--gpu)
fi

if [ "${GUI}" = "1" ] || [ "${GUI}" = "true" ]; then
    CREATE_ARGS+=(--forward "${NOVNC_PORT}")
    CMD_ARGS=(/bin/start-freehand-desktop.sh)
    echo "=========================================================="
    echo " FreeHand (OpenShell + noVNC GUI) を起動します"
    echo " 起動後、ブラウザで http://127.0.0.1:${NOVNC_PORT}/vnc.html を開いてください"
    echo " (または openshell service expose で公開可能)"
    echo "=========================================================="
else
    CMD_ARGS=(freehand "$@")
fi

if [ -n "${PROVIDER_NAME}" ]; then
    echo "ℹ️ Provider '${PROVIDER_NAME}' を作成後にアタッチする場合は以下を実行してください:"
    echo "   openshell sandbox provider attach ${SANDBOX_NAME} ${PROVIDER_NAME} --wait"
fi

echo "🚀 実行コマンド: openshell ${CREATE_ARGS[*]} -- ${CMD_ARGS[*]}"
exec openshell "${CREATE_ARGS[@]}" -- "${CMD_ARGS[@]}"
