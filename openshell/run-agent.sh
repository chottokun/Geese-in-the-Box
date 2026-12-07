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
#   OPENSHELL_PROVIDER=<name>   (--provider <name> を付与し商用LLM一括許可を抑止)
#   PROVIDER_MANAGED=1          (ベースポリシー側の商用LLM一括許可を抑止)
#   AGENT_IMAGE=<image>         (イメージ参照の上書き)
#   SANDBOX_NAME=<name>         (サンドボックス名の上書き)
#   SKIP_AUDIT=1                (終了後のワークスペース事後監査をスキップ)
#   DRY_RUN=1                   (実行せずコマンドと生成ポリシーのみ表示)
# ==========================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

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
SKIP_AUDIT="${SKIP_AUDIT:-0}"
SANDBOX_NAME="${SANDBOX_NAME:-${AGENT}-sandbox}"
PROVIDER_NAME="${OPENSHELL_PROVIDER:-}"

if [ "${DRY_RUN}" != "1" ] && ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    exit 1
fi

META_JSON="$(uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" --agent "${AGENT}" --print-meta)"
IMAGE_NAME="${AGENT_IMAGE:-$(printf '%s' "${META_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["image"])')}"

if [ "${DRY_RUN}" = "1" ]; then
    POLICY_FILE="$(mktemp "/tmp/openshell-policy-${AGENT}-XXXXXX.yaml")"
    trap 'rm -f "${POLICY_FILE}"' EXIT
else
    mkdir -p "${REPO_ROOT}/data"
    POLICY_FILE="${REPO_ROOT}/data/last-policy-${SANDBOX_NAME}.yaml"
fi

RENDER_ARGS=(
    --agent "${AGENT}"
    --profile "${POLICY_PROFILE}"
    --output "${POLICY_FILE}"
)
if [ -n "${PROVIDER_NAME}" ] || [ "${PROVIDER_MANAGED:-0}" = "1" ]; then
    RENDER_ARGS+=(--provider-managed)
fi

uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" "${RENDER_ARGS[@]}"

if command -v openshell >/dev/null 2>&1 && [ "${DRY_RUN}" != "1" ]; then
    openshell policy lint "${POLICY_FILE}"
fi

CREATE_ARGS=(
    sandbox create
    --name "${SANDBOX_NAME}"
    --from "${IMAGE_NAME}"
    --policy "${POLICY_FILE}"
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
    echo "生成ポリシー: ${POLICY_FILE}"
    exit 0
fi

set +e
openshell "${CREATE_ARGS[@]}" -- "${CMD_ARGS[@]}"
EXIT_CODE=$?
set -e

if [ "${SKIP_AUDIT}" != "1" ]; then
    TARGET_WS="${WORKSPACE_DIR:-${REPO_ROOT}/workspace}"
    echo "=== セッション終了後ワークスペース事後監査を実行します (${TARGET_WS}) ==="
    set +e
    uv run python "${REPO_ROOT}/bin/audit-workspace.py" "${TARGET_WS}"
    AUDIT_EXIT=$?
    set -e
    if [ "${AUDIT_EXIT}" -ne 0 ]; then
        echo "[WARN] ワークスペース事後監査で要確認項目が検出されました (exit=${AUDIT_EXIT})。上記結果を確認してください。" >&2
    fi
fi

exit "${EXIT_CODE}"
