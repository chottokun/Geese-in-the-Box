---
type: "architecture"
title: "隔離モデルと多層防御"
description: "NVIDIA OpenShell 0.1.11 によるカーネル境界隔離、ビルド時検証、ワークスペース事後監査の多層防御モデル"
status: "stable"
tags: ["openshell", "landlock", "seccomp", "security", "isolation"]
---

# 隔離モデルと多層防御

Geese-in-the-Box v2 は、AI エージェントの実行境界をエージェント自身のプロンプトやハーネスに委ねず、外側の専用ランタイム（NVIDIA OpenShell 0.1.11）とビルド時・事後検査で担保します。

## 1. ビルド時信頼・実行時ゼロトラスト
- **ビルド時検証 (`bin/build-verified-image.sh`)**: 必要な apt / pip パッケージを `profiles/*.yaml` で宣言してビルド時に同梱し、`/opt/sbom/python-packages.json`・`pip-audit`・イメージダイジェスト記録・（導入環境では）Trivy スキャンを実施します。
- **軽量 CLI 単一ステージ**: 全 6 エージェントの Dockerfile から X11 / Xfce4 / noVNC / Electron を排除し、攻撃面と OS パッケージ由来の脆弱性を最小化しています。
- **実行時デフォルト拒否**: 実行時はパッケージレジストリ（PyPI / apt / npm）への通信を閉じ、許可済み LLM API のみをバイナリ限定で通します。

## 2. OpenShell 0.1.11 によるカーネル・境界隔離
- **Landlock LSM**: `openshell/agents.yaml` と `openshell/render-policy.py` により、システム領域は読み取り専用、書き込みは `/workspace`・`/tmp`・エージェント固有の設定ディレクトリのみへ限定します（`/opt` は一括開放せず、必要なエージェントへ最小権限で `read_only` 付与）。
- **seccomp & 非 root 実行**: 全エージェントは非 root ユーザー（`sandboxuser`）で動作し、危険なシステムコールをカーネルレベルで遮断します。
- **クレデンシャル境界隔離**: `openshell profile` でプロバイダプロファイルを事前インポートし、`openshell sandbox provider attach` を用いることで、サンドボックス内に生 API キーを置かずに承認済みエンドポイントのみへ認証を注入できます。
- **GPU パススルー**: `USE_GPU=1`（`--gpu`）有効時も Landlock およびネットワーク遮断は維持されます。

## 3. ワークスペース事後監査（境界外の補完）
OpenShell + Landlock でも、共有マウントされた `/workspace` への書き込み自体や許可済み API 経由の持ち出しは防げません。そのため、セッション終了後に `make audit-workspace`（`bin/audit-workspace.py`）で `.git/hooks` 改ざん・危険な `.git/config`・生シークレット漏洩を機械検査します。
