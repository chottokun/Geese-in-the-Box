#!/bin/bash
set -euo pipefail

# ==========================================================
# NVIDIA OpenShell v0.1.x 実機 E2E 検証スクリプト
# ホスト環境で OpenShell Gateway が稼働している状態で実行し、
# 1) ポリシー静的検証
# 2) デフォルト拒否による未許可外部通信の遮断 (OCSF DENIED)
# 3) サンドボックス内環境変数に生 API キーが存在しないこと
# 4) 動的ポリシー更新 (openshell policy update)
# 5) ワークスペース事後監査 (bin/audit-workspace.py)
# を一気通貫で確認する。
# ==========================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SANDBOX_NAME="${SANDBOX_NAME:-geese-e2e-check}"
IMAGE_NAME="${FREEHAND_IMAGE:-ghcr.io/chottokun/geese-in-the-box/freehand-agent:latest}"
POLICY_FILE="${REPO_ROOT}/openshell/policies/freehand-default.yaml"

if ! command -v openshell >/dev/null 2>&1; then
    echo "エラー: openshell CLI が見つかりません。OpenShell 導入済みホストで実行してください。" >&2
    exit 1
fi

echo "=== [1/5] OpenShell Gateway 接続確認 & ポリシー静的検証 ==="
openshell status
uv run --with pyyaml python "${REPO_ROOT}/openshell/validate-policy.py"

cleanup() {
    openshell sandbox delete "${SANDBOX_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "=== [2/5] 厳格ポリシーでのサンドボックス起動 & 未許可通信遮断テスト ==="
if openshell sandbox create \
    --name "${SANDBOX_NAME}" \
    --from "${IMAGE_NAME}" \
    --policy "${POLICY_FILE}" \
    -- curl -sS --max-time 5 https://example.com >/dev/null 2>&1; then
    echo "[FAIL] 未許可ドメイン (example.com) への通信が成功してしまいました。" >&2
    exit 1
else
    echo "[OK] 未許可ドメイン (example.com) への通信が遮断されました。"
fi

echo "=== [3/5] サンドボックス内の生シークレット非露出確認 ==="
ENV_LEAK="$(openshell sandbox exec "${SANDBOX_NAME}" -- env | grep -E '^(OPENAI|ANTHROPIC|GOOGLE)_API_KEY=sk-' || true)"
if [ -n "${ENV_LEAK}" ]; then
    echo "[FAIL] サンドボックス内に生の API キーが露出しています。" >&2
    exit 1
fi
echo "[OK] サンドボックス環境変数に生 API キーは検出されませんでした。"

echo "=== [4/5] 動的ポリシー更新 (openshell policy update) の動作確認 ==="
openshell policy update "${SANDBOX_NAME}" --rule-name e2e_tmp_allow --allow-host example.com --port 443
openshell policy update "${SANDBOX_NAME}" --remove-rule e2e_tmp_allow
echo "[OK] 動的ルールの追加および削除が正常に完了しました。"

echo "=== [5/5] ワークスペース事後監査チェック ==="
uv run python "${REPO_ROOT}/bin/audit-workspace.py" "${REPO_ROOT}/workspace"
echo "✅ OpenShell E2E 検証が完了しました。"
