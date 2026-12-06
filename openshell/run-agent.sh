#!/bin/bash
set -euo pipefail

# ==========================================================
# 全 6 エージェント統一 NVIDIA OpenShell 起動ランチャー
# 使い方:
#   ./openshell/run-agent.sh <agent> [-- <追加引数...>]
#   対応エージェント: goose | opencode | openclaw | dsh | hermes | freehand
#
# 環境変数オプション:
#   POLICY_PROFILE=default|dev  (既定: default)
#   USE_GPU=1                   (--gpu を付与)
#   GUI=1                       (noVNC / Web UI ポートフォワード + GUI 起動)
#   OPENSHELL_PROVIDER=<name>   (アタッチ案内用プロバイダ名)
#   AGENT_IMAGE=<image>         (カスタム検証済みイメージで上書き)
#   DRY_RUN=1                   (実行せずコマンドと生成ポリシーを表示)
# ==========================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ $# -lt 1 ]; then
    echo "使い方: $0 <goose|opencode|openclaw|dsh|hermes|freehand> [args...]" >&2
    exit 1
fi

AGENT="$1"
shift
if [ "${1:-}" = "--" ]; then
    shift
fi

POLICY_PROFILE="${POLICY_PROFILE:-default}"
USE_GPU="${USE_GPU:-0}"
GUI="${GUI:-0}"
DRY_RUN="${DRY_RUN:-0}"
SANDBOX_NAME="${SANDBOX_NAME:-${AGENT}-sandbox}"
PROVIDER_NAME="${OPENSHELL_PROVIDER:-}"

if [ "${DRY_RUN}" != "1" ] && ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    echo "インストール手順: https://docs.nvidia.com/openshell/about/installation" >&2
    exit 1
fi

# メタデータ取得および一時ポリシー YAML 生成 (生成時に静的セキュリティ検証も実施)
META_JSON="$(uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" --agent "${AGENT}" --print-meta)"
IMAGE_NAME="${AGENT_IMAGE:-$(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["image"])')}"

POLICY_TMP="$(mktemp "/tmp/openshell-policy-${AGENT}-XXXXXX.yaml")"
trap 'rm -f "${POLICY_TMP}"' EXIT

RENDER_ARGS=(--agent "${AGENT}" --profile "${POLICY_PROFILE}" --output "${POLICY_TMP}")
if [ "${GUI}" = "1" ] || [ "${GUI}" = "true" ]; then
    RENDER_ARGS+=(--gui)
fi
uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" "${RENDER_ARGS[@]}"

CREATE_ARGS=(
    sandbox create
    --name "${SANDBOX_NAME}"
    --from "${IMAGE_NAME}"
    --policy "${POLICY_TMP}"
)

if [ "${USE_GPU}" = "1" ] || [ "${USE_GPU}" = "true" ]; then
    CREATE_ARGS+=(--gpu)
fi

CMD_ARGS=()
if [ "${GUI}" = "1" ] || [ "${GUI}" = "true" ]; then
    while IFS= read -r port; do
        [ -n "${port}" ] && CREATE_ARGS+=(--forward "${port}")
    done < <(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; [print(p) for p in json.load(sys.stdin).get("gui_ports", [])]')

    while IFS= read -r tok; do
        [ -n "${tok}" ] && CMD_ARGS+=("${tok}")
    done < <(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; [print(c) for c in json.load(sys.stdin)["gui_cmd"]]')
else
    while IFS= read -r tok; do
        [ -n "${tok}" ] && CMD_ARGS+=("${tok}")
    done < <(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; [print(c) for c in json.load(sys.stdin)["cli_cmd"]]')
    CMD_ARGS+=("$@")
fi

if [ -n "${PROVIDER_NAME}" ]; then
    echo "ℹ️ Provider '${PROVIDER_NAME}' アタッチコマンド:"
    echo "   openshell sandbox provider attach ${SANDBOX_NAME} ${PROVIDER_NAME} --wait"
fi

echo "🚀 実行コマンド: openshell ${CREATE_ARGS[*]} -- ${CMD_ARGS[*]}"
if [ "${DRY_RUN}" = "1" ]; then
    echo "📄 生成ポリシー: ${POLICY_TMP}"
    exit 0
fi

exec openshell "${CREATE_ARGS[@]}" -- "${CMD_ARGS[@]}"
