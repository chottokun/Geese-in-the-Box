---
type: "index"
title: "Geese-in-the-Box v2 ドキュメントインデックス"
description: "NVIDIA OpenShell 0.1.11 専任サンドボックス・軽量 CLI ビルド・ホスト動作 Control Panel の技術ドキュメント一覧"
status: "stable"
---

# Geese-in-the-Box v2 ドキュメントインデックス

Geese-in-the-Box v2 は、NVIDIA OpenShell 0.1.11 と軽量 CLI エージェントイメージを組み合わせた自律型 AI エージェント隔離基盤です。旧 Docker Compose（Squid / Nginx / Dozzle / noVNC）構成は `v1-docker-squid` タグに凍結保存されています。

## Architecture（セキュリティ境界・通信制御）
- [隔離モデルと多層防御 (isolation_model.md)](architecture/isolation_model.md)
- [宣言的 Egress 制御と動的ポリシー更新 (egress_control.md)](architecture/egress_control.md)

## Domain（エージェント・CLI・ワークスペース運用）
- [対応 6 エージェント比較 (agents_comparison.md)](domain/agents_comparison.md)
- [CLI コマンド・運用ガイド (cli_guide.md)](domain/cli_guide.md)
- [ワークスペース共有と事後監査 (workspace_sharing.md)](domain/workspace_sharing.md)

## Infrastructure（制御 UI・観測性）
- [Control Panel 設計と OpenShell 連携 (control_panel.md)](infrastructure/control_panel.md)
- [可観測性・FreeHand メータリング・予算ガード (observability.md)](infrastructure/observability.md)

## 変更履歴
- [ドキュメント更新ログ (log.md)](log.md)
