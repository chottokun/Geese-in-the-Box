#!/bin/bash
# ==========================================================
# NVIDIA OpenShell 0.1.11 実機 E2E 検証スクリプト
# ==========================================================
# 1) Gateway preflight & ポリシー静的検証 / openshell policy lint
# 2) デフォルト拒否による未許可通信遮断 (OCSF テキストログ DENIED 確認)
# 3) バイナリ限定ルール検証 (/usr/bin/curl から api.openai.com が拒否されること)
# 4) 動的ポリシー更新 (--add-endpoint / --remove-rule / --wait)
# 5) ワークスペース事後監査 (bin/audit-workspace.py)
# ==========================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SANDBOX_NAME="${SANDBOX_NAME:-geese-e2e-check}"
IMAGE_NAME="${FREEHAND_IMAGE:-geese-in-the-box/freehand-e2e:cli}"
BUILT_TEMP_IMAGE=0

if ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。" >&2
    exit 1
fi

echo "=== [1/6] OpenShell Gateway 接続 & preflight & ポリシー静的検証 ==="
openshell status
if command -v openshell-gateway >/dev/null 2>&1; then
    openshell-gateway config preflight --path "${SCRIPT_DIR}/gateway.toml.example"
fi
uv run --with pyyaml python "${SCRIPT_DIR}/validate-policy.py"
uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" --validate-all

POLICY_TMP="$(mktemp "/tmp/openshell-e2e-policy-XXXXXX.yaml")"
cleanup() {
    openshell sandbox delete "${SANDBOX_NAME}" >/dev/null 2>&1 || true
    rm -f "${POLICY_TMP}"
    if [ "${BUILT_TEMP_IMAGE}" -eq 1 ]; then
        docker rmi "${IMAGE_NAME}" >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

uv run --with pyyaml python "${SCRIPT_DIR}/render-policy.py" \
    --agent freehand \
    --profile default \
    --output "${POLICY_TMP}"
openshell policy lint "${POLICY_TMP}"

if ! docker image inspect "${IMAGE_NAME}" >/dev/null 2>&1; then
    echo "=== [準備] E2E 用 FreeHand CLI イメージをビルドします (${IMAGE_NAME}) ==="
    docker build --target cli -f "${REPO_ROOT}/docker/Dockerfile.freehand" -t "${IMAGE_NAME}" "${REPO_ROOT}"
    BUILT_TEMP_IMAGE=1
fi

echo "=== [2/6] 厳格ポリシーでのサンドボックス起動 (--detach) ==="
openshell sandbox delete "${SANDBOX_NAME}" >/dev/null 2>&1 || true
openshell sandbox create \
    --name "${SANDBOX_NAME}" \
    --from "${IMAGE_NAME}" \
    --policy "${POLICY_TMP}" \
    --detach \
    -- sleep 300

echo "=== [3/6] 未許可ドメイン遮断 & OCSF テキストログ確認 ==="
if openshell sandbox exec "${SANDBOX_NAME}" -- curl -sS --max-time 5 https://example.com >/dev/null 2>&1; then
    echo "[FAIL] 未許可ドメイン (example.com) への通信が成功してしまいました。" >&2
    exit 1
fi
sleep 1
if openshell logs "${SANDBOX_NAME}" -n 50 --source sandbox | grep -q "DENIED"; then
    echo "[OK] 未許可ドメインが遮断され、OCSF ログに DENIED が記録されました。"
else
    echo "[FAIL] OCSF ログに DENIED が見つかりませんでした。" >&2
    exit 1
fi

echo "=== [4/6] バイナリ限定ポリシー確認 (/usr/bin/curl -> api.openai.com 拒否) ==="
if openshell sandbox exec "${SANDBOX_NAME}" -- curl -sS --max-time 5 https://api.openai.com/v1/models >/dev/null 2>&1; then
    echo "[FAIL] 許可外バイナリ (/usr/bin/curl) からの api.openai.com 通信が通ってしまいました。" >&2
    exit 1
fi
echo "[OK] 許可外バイナリからの通信は拒否されました。"

echo "=== [5/6] 動的ポリシー更新 (0.1.11 実フラグ) ==="
openshell policy update "${SANDBOX_NAME}" \
    --rule-name e2e_tmp_allow \
    --binary /usr/bin/curl \
    --add-endpoint example.com:443:read-only:rest:enforce \
    --wait
openshell policy update "${SANDBOX_NAME}" \
    --remove-rule e2e_tmp_allow \
    --wait
echo "[OK] 動的ルールの追加および削除が完了しました。"

echo "=== [6/6] ワークスペース事後監査チェック ==="
uv run python "${REPO_ROOT}/bin/audit-workspace.py" "${REPO_ROOT}/workspace"
echo "[OK] OpenShell 0.1.11 実機 E2E 検証が完了しました。"
