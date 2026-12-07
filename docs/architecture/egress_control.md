---
type: "architecture"
title: "宣言的 Egress 制御と動的ポリシー更新"
description: "openshell/agents.yaml からのポリシー生成、静的検証、openshell policy update による動的制御"
status: "stable"
tags: ["openshell", "egress", "policy", "l7"]
---

# 宣言的 Egress 制御と動的ポリシー更新

## 1. ポリシーの単一情報源と生成
全 6 エージェントのバイナリパス・Landlock 読み書きパス・公開ポートは `openshell/agents.yaml` に一元管理しています。

- `openshell/render-policy.py`: `agents.yaml` から OpenShell 0.1.11 準拠のポリシー YAML（ルート直下に `version: 1`, `filesystem_policy`, `landlock`, `network_policies` を配置。`0.1.11` で拒否される `sandbox:` キーは不使用）を動的生成します。
- `openshell/validate-policy.py`: ワイルドカードホスト許可、root 実行、危険な RW パス、`sandbox:` キー混入、生シークレット混入、および `openshell/gateway.toml.example` の Schema Version 2 準拠を静的検査します。

```bash
make openshell-validate
```

## 2. プロファイル別ポリシー・Provider 連携
- `default`（既定）: 承認済み LLM API エンドポイントのみをエージェントの実行バイナリ限定で許可します。
- `dev`: `default` に加え、開発用途の読み取り専用エンドポイント等を明示的な L7 ルールで許可します。
- `--provider-managed`（`OPENSHELL_PROVIDER` 指定時に自動付与）: ベースポリシー側の全商用 LLM 一括許可を抑止し、`openshell/providers/*.yaml` 経由でアタッチした Provider のエンドポイントのみへ通信を限定します（例: `OPENSHELL_PROVIDER=local-openai` でローカル閉域運用）。

## 3. 実行中の動的更新 (`openshell policy update`)
OpenShell 0.1.11 の実フラグを用い、稼働中サンドボックスのルールを再起動なしで更新できます。

- **追加**: `openshell policy update <sandbox> --rule-name cp_<domain> --any-binary --add-allow <domain>:443:GET:/** --wait`（または `--add-endpoint`）
- **削除**: `openshell policy update <sandbox> --remove-rule cp_<domain> --wait`
- **検証**: `--dry-run` で適用前のマージ結果を確認可能。

Control Panel の一時許可（TTL 自動失効）および緊急キルスイッチは、`control-panel/app/backend.py`（`OpenShellBackend`）経由でこれらのコマンドを呼び出します。
