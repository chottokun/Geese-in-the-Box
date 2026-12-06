#!/bin/bash
set -euo pipefail

# ==========================================================
# ビルド時セキュリティチェック付きイメージビルダー
# - 任意ライブラリ (EXTRA_APT_PACKAGES / EXTRA_PIP_PACKAGES) をビルド時に事前同梱
# - pip-audit / Trivy による脆弱性スキャンと SBOM (/opt/sbom) のホスト抽出
# - 実行時に PyPI/apt 通信を閉じた厳格サンドボックス (OpenShell 等) で安全に利用可能
# ==========================================================

AGENT="${1:-freehand}"
IMAGE_TAG="${IMAGE_TAG:-local-verified}"
IMAGE_NAME="geese-in-the-box/${AGENT}-agent:${IMAGE_TAG}"
DOCKERFILE="docker/Dockerfile.${AGENT}"
SBOM_DIR="logs/sbom/${AGENT}"
EXTRA_APT_PACKAGES="${EXTRA_APT_PACKAGES:-}"
EXTRA_PIP_PACKAGES="${EXTRA_PIP_PACKAGES:-}"
FAIL_ON_VULN="${FAIL_ON_VULN:-0}"
TRIVY_SEVERITY="${TRIVY_SEVERITY:-HIGH,CRITICAL}"

if [ ! -f "${DOCKERFILE}" ]; then
    echo "エラー: Dockerfile が見つかりません: ${DOCKERFILE}" >&2
    exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "エラー: docker コマンドが見つかりません。" >&2
    exit 1
fi

mkdir -p "${SBOM_DIR}"

echo "=== [1/3] イメージビルド (${IMAGE_NAME}) ==="
docker build \
    -f "${DOCKERFILE}" \
    --build-arg "EXTRA_APT_PACKAGES=${EXTRA_APT_PACKAGES}" \
    --build-arg "EXTRA_PIP_PACKAGES=${EXTRA_PIP_PACKAGES}" \
    --build-arg "FAIL_ON_VULN=${FAIL_ON_VULN}" \
    -t "${IMAGE_NAME}" \
    .

echo "=== [2/3] ビルド時 SBOM / pip-audit 結果の抽出 (${SBOM_DIR}) ==="
CID="$(docker create "${IMAGE_NAME}")"
trap 'docker rm -f "${CID}" >/dev/null 2>&1 || true' EXIT
docker cp "${CID}:/opt/sbom/." "${SBOM_DIR}/" 2>/dev/null || echo "ℹ️ /opt/sbom が見つからないためスキップしました。"

IMAGE_ID="$(docker image inspect --format '{{.Id}}' "${IMAGE_NAME}")"
echo "${IMAGE_ID}" > "${SBOM_DIR}/image-digest.txt"
echo "  -> Image ID: ${IMAGE_ID}"

echo "=== [3/3] イメージ脆弱性スキャン (Trivy) ==="
if command -v trivy >/dev/null 2>&1; then
    TRIVY_ARGS=(image --severity "${TRIVY_SEVERITY}" --format json --output "${SBOM_DIR}/trivy-report.json")
    if [ "${FAIL_ON_VULN}" = "1" ]; then
        TRIVY_ARGS+=(--exit-code 1)
    fi
    trivy "${TRIVY_ARGS[@]}" "${IMAGE_NAME}"
    echo "  -> Trivy レポートを保存しました: ${SBOM_DIR}/trivy-report.json"
else
    echo "ℹ️ trivy が未導入のため OS パッケージスキャンをスキップしました (CI または Trivy 導入環境で有効化)。"
fi

echo "✅ ビルド時検証が完了しました: ${IMAGE_NAME}"
echo "   OpenShell での厳格実行例:"
echo "   FREEHAND_IMAGE=${IMAGE_NAME} POLICY_PROFILE=default ./openshell/run-freehand.sh"
