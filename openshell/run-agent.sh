#!/bin/bash
# ==========================================================
# Geese-in-the-Box: 全 6 エージェント NVIDIA OpenShell 0.1.11 ランチャー
# ==========================================================
# 使い方:
#   ./openshell/run-agent.sh <agent> [-- <追加引数...>]
#   対応エージェント: goose | opencode | openclaw | dsh | hermes | freehand
#
# 環境変数オプション:
#   POLICY_PROFILE=default|dev  (既定: default)
#   USE_GPU=1                   (--gpu を付与)
#   EXPOSE_WEB=1                (ループバック Web UI 用 --expose <port> を付与)
#   OPENSHELL_PROVIDER=<name>   (--provider <name> を付与)
#   AGENT_IMAGE=<image>         (イメージ参照の上書き)
#   SANDBOX_NAME=<name>         (サンドボックス名の上書き)
#   DRY_RUN=1                   (実行せずコマンドと生成ポリシーのみ表示)
# ==========================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ $# -lt 1 ]; then
    echo "使い方: $0 <goose|opencode|openclaw|dsh|hermes|freehand> [-- <args...>]" >&2
    exit 1
fi

AGENT="$1"
shift
if [ "${1:-}" = "--" ]; then
    shift
fi

POLICY_PROFILE="${POLICY_PROFILE:-default}"
USE_GPU="${USE_GPU:-0}"
EXPOSE_WEB="${EXPOSE_WEB:-0}"
DRY_RUN="${DRY_RUN:-0}"
SANDBOX_NAME="${SANDBOX_NAME:-${AGENT}-sandbox}"
PROVIDER_NAME="${OPENSHELL_PROVIDER:-}"

if [ "${DRY_RUN}" != "1" ] && ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    exit 1
fi

META_JSON="$(uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" --agent "${AGENT}" --print-meta)"
IMAGE_NAME="${AGENT_IMAGE:-$(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["image"])')}"

POLICY_TMP="$(mktemp "/tmp/openshell-policy-${AGENT}-XXXXXX.yaml")"
trap 'rm -f "${POLICY_TMP}"' EXIT

RENDER_ARGS=(
    --agent "${AGENT}"
    --profile "${POLICY_PROFILE}"
    --output "${POLICY_TMP}"
)
if [ -n "${PROVIDER_NAME}" ] || [ "${PROVIDER_MANAGED:-0}" = "1" ]; then
    RENDER_ARGS+=(--provider-managed)
fi

uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" "${RENDER_ARGS[@]}"

if command -v openshell >/dev/null 2>&1 && [ "${DRY_RUN}" != "1" ]; then
    openshell policy lint "${POLICY_TMP}"
fi

CREATE_ARGS=(
    sandbox create
    --name "${SANDBOX_NAME}"
    --from "${IMAGE_NAME}"
    --policy "${POLICY_TMP}"
    --env HOME=/home/sandboxuser
)

if [ "${USE_GPU}" = "1" ] || [ "${USE_GPU}" = "true" ]; then
    CREATE_ARGS+=(--gpu)
fi

if [ -n "${PROVIDER_NAME}" ]; then
    CREATE_ARGS+=(--provider "${PROVIDER_NAME}")
fi

if [ "${EXPOSE_WEB}" = "1" ] || [ "${EXPOSE_WEB}" = "true" ]; then
    while IFS= read -r port; do
        [ -n "${port}" ] && CREATE_ARGS+=(--expose "${port}")
    done < <(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; [print(p) for p in json.load(sys.stdin).get("expose_ports", [])]')
fi

CMD_ARGS=()
while IFS= read -r tok; do
    [ -n "${tok}" ] && CMD_ARGS+=("${tok}")
done < <(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; [print(c) for c in json.load(sys.stdin)["cli_cmd"]]')
CMD_ARGS+=("$@")

printf '実行コマンド: openshell'
printf ' %q' "${CREATE_ARGS[@]}"
printf ' --'
printf ' %q' "${CMD_ARGS[@]}"
printf '\n'

if [ "${DRY_RUN}" = "1" ]; then
    echo "生成ポリシー: ${POLICY_TMP}"
    exit 0
fi

exec openshell "${CREATE_ARGS[@]}" -- "${CMD_ARGS[@]}"
