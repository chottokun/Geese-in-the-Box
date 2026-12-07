#!/bin/bash
# ==========================================================
# Geese-in-the-Box v2: プロファイル検証済みイメージビルダー
# ==========================================================
# 指定された YAML プロファイルに基づき、マルチステージ Dockerfile を
# ビルドし、SBOM・pip-audit・イメージダイジェスト・Trivy 結果を出力する。
# ==========================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

AGENT=""
PROFILE="minimal"
TARGET=""
TAG=""
OUTPUT_DIR=""
FAIL_ON_VULN="${FAIL_ON_VULN:-}"
DRY_RUN=0

usage() {
    cat <<'EOF'
使い方: build-verified-image.sh [オプション]

オプション:
  --agent <name>          対象エージェント (freehand|goose|opencode|openclaw|dsh|hermes)
  --profile <name|path>   使用するプロファイル名または YAML パス (デフォルト: minimal)
  --target <cli>          ビルドターゲット (デフォルト: cli。単一 CLI ステージ構成)
  --tag <image:tag>       出力イメージタグ (未指定時は geese-freehand:<profile>-<target>)
  --output-dir <dir>      SBOM・ダイジェスト出力先 (デフォルト: logs/sbom/<profile>-<target>)
  --fail-on-vuln          脆弱性検知時にビルドを失敗させる (FAIL_ON_VULN=1)
  --dry-run               実際のビルドを実行せずコマンドと展開結果のみ表示
  -h, --help              このヘルプを表示
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --agent)
            AGENT="${2:-}"
            shift 2
            ;;
        --profile)
            PROFILE="${2:-}"
            shift 2
            ;;
        --target)
            TARGET="${2:-}"
            shift 2
            ;;
        --tag)
            TAG="${2:-}"
            shift 2
            ;;
        --output-dir)
            OUTPUT_DIR="${2:-}"
            shift 2
            ;;
        --fail-on-vuln)
            FAIL_ON_VULN="1"
            shift
            ;;
        --dry-run)
            DRY_RUN=1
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

if [ -z "$PROFILE" ]; then
    echo "エラー: --profile が空です。" >&2
    exit 2
fi

if [ -f "$PROFILE" ]; then
    PROFILE_PATH="$PROFILE"
elif [ -f "${REPO_ROOT}/profiles/${PROFILE}.yaml" ]; then
    PROFILE_PATH="${REPO_ROOT}/profiles/${PROFILE}.yaml"
else
    echo "エラー: プロファイル '${PROFILE}' が見つかりません。" >&2
    exit 1
fi

# YAML プロファイルから設定値を安全に抽出
read_profile_fields() {
    uv run --with pyyaml python - "$1" <<'PYEOF'
import json
import sys
import yaml

with open(sys.argv[1], "r", encoding="utf-8") as f:
    data = yaml.safe_load(f) or {}

if not isinstance(data, dict):
    raise SystemExit("プロファイル YAML のルートはマッピングである必要があります。")

apt_pkgs = data.get("apt_packages") or []
pip_pkgs = data.get("pip_packages") or []
if not isinstance(apt_pkgs, list) or not isinstance(pip_pkgs, list):
    raise SystemExit("apt_packages / pip_packages はリストである必要があります。")

out = {
    "name": str(data.get("name") or "custom"),
    "dockerfile": str(data.get("dockerfile") or "docker/Dockerfile.freehand"),
    "default_target": str(data.get("default_target") or "cli"),
    "apt_packages": " ".join(str(x) for x in apt_pkgs),
    "pip_packages": " ".join(str(x) for x in pip_pkgs),
    "fail_on_vuln": "1" if data.get("fail_on_vuln") else "0",
}
print(json.dumps(out))
PYEOF
}

PROFILE_JSON="$(read_profile_fields "$PROFILE_PATH")"

get_json_field() {
    python3 -c 'import json, sys; print(json.loads(sys.argv[1])[sys.argv[2]])' "$PROFILE_JSON" "$1"
}

PROFILE_NAME="$(get_json_field name)"
DOCKERFILE="$(get_json_field dockerfile)"
if [ -n "$AGENT" ]; then
    case "$AGENT" in
        goose) DOCKERFILE="goose/Dockerfile" ;;
        freehand|opencode|openclaw|dsh|hermes) DOCKERFILE="docker/Dockerfile.${AGENT}" ;;
        *)
            echo "エラー: 未対応のエージェントです: ${AGENT}" >&2
            exit 2
            ;;
    esac
fi
DEFAULT_TARGET="$(get_json_field default_target)"
PROFILE_APT="$(get_json_field apt_packages)"
PROFILE_PIP="$(get_json_field pip_packages)"
PROFILE_FAIL_ON_VULN="$(get_json_field fail_on_vuln)"

if [ -z "$TARGET" ]; then
    TARGET="$DEFAULT_TARGET"
fi

case "$TARGET" in
    cli) ;;
    *)
        echo "エラー: --target は 'cli' のみサポートしています (指定値: '${TARGET}')。旧 GUI 構成は v1-docker-squid タグを参照してください。" >&2
        exit 2
        ;;
esac

if [ -z "$FAIL_ON_VULN" ]; then
    FAIL_ON_VULN="$PROFILE_FAIL_ON_VULN"
fi

# 環境変数の EXTRA_APT_PACKAGES / EXTRA_PIP_PACKAGES があれば追記
COMBINED_APT="${PROFILE_APT}"
if [ -n "${EXTRA_APT_PACKAGES:-}" ]; then
    COMBINED_APT="${COMBINED_APT:+${COMBINED_APT} }${EXTRA_APT_PACKAGES}"
fi

COMBINED_PIP="${PROFILE_PIP}"
if [ -n "${EXTRA_PIP_PACKAGES:-}" ]; then
    COMBINED_PIP="${COMBINED_PIP:+${COMBINED_PIP} }${EXTRA_PIP_PACKAGES}"
fi

if [ -z "$TAG" ]; then
    if [ -n "$AGENT" ]; then
        TAG="geese-${AGENT}:${PROFILE_NAME}-${TARGET}"
    else
        TAG="geese-freehand:${PROFILE_NAME}-${TARGET}"
    fi
fi

if [ -z "$OUTPUT_DIR" ]; then
    if [ -n "$AGENT" ]; then
        OUTPUT_DIR="${REPO_ROOT}/logs/sbom/${AGENT}-${PROFILE_NAME}-${TARGET}"
    else
        OUTPUT_DIR="${REPO_ROOT}/logs/sbom/${PROFILE_NAME}-${TARGET}"
    fi
fi

DOCKERFILE_PATH="${REPO_ROOT}/${DOCKERFILE}"
if [ ! -f "$DOCKERFILE_PATH" ]; then
    echo "エラー: Dockerfile '${DOCKERFILE_PATH}' が見つかりません。" >&2
    exit 1
fi

BUILD_ARGS=(
    docker build
    --target "$TARGET"
    -f "$DOCKERFILE_PATH"
    --build-arg "EXTRA_APT_PACKAGES=${COMBINED_APT}"
    --build-arg "EXTRA_PIP_PACKAGES=${COMBINED_PIP}"
    --build-arg "FAIL_ON_VULN=${FAIL_ON_VULN}"
    -t "$TAG"
    "$REPO_ROOT"
)

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] プロファイル: ${PROFILE_NAME} (${PROFILE_PATH})"
    echo "[dry-run] ターゲット  : ${TARGET}"
    echo "[dry-run] タグ        : ${TAG}"
    echo "[dry-run] 出力先      : ${OUTPUT_DIR}"
    echo "[dry-run] APT パッケージ: ${COMBINED_APT:-<なし>}"
    echo "[dry-run] PIP パッケージ: ${COMBINED_PIP:-<なし>}"
    echo "[dry-run] FAIL_ON_VULN  : ${FAIL_ON_VULN}"
    printf '[dry-run] コマンド    :'
    printf ' %q' "${BUILD_ARGS[@]}"
    printf '\n'
    exit 0
fi

echo "=== 検証済みイメージをビルドします (${TAG}) ==="
"${BUILD_ARGS[@]}"

mkdir -p "$OUTPUT_DIR"

echo "=== SBOM / pip-audit 結果を抽出します ==="
CONTAINER_ID="$(docker create "$TAG")"
cleanup_container() {
    docker rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
}
trap cleanup_container EXIT

docker cp "${CONTAINER_ID}:/opt/sbom/python-packages.json" "${OUTPUT_DIR}/python-packages.json" 2>/dev/null || true
docker cp "${CONTAINER_ID}:/opt/sbom/pip-audit.json" "${OUTPUT_DIR}/pip-audit.json" || true

echo "=== イメージダイジェストを記録します ==="
docker image inspect --format '{{.Id}}' "$TAG" > "${OUTPUT_DIR}/image-digest.txt"

if command -v trivy >/dev/null 2>&1; then
    echo "=== Trivy 脆弱性スキャンを実行します ==="
    trivy_args=(trivy image --format json --output "${OUTPUT_DIR}/trivy.json")
    if [ "$FAIL_ON_VULN" = "1" ]; then
        trivy_args+=(--exit-code 1)
    fi
    "${trivy_args[@]}" "$TAG"
else
    echo "警告: trivy がインストールされていないため、OS パッケージスキャンをスキップします。" >&2
fi

echo "=== 完了: ${OUTPUT_DIR} ==="
