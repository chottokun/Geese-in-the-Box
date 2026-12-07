---
type: "domain"
title: "対応 6 エージェント比較"
description: "Geese-in-the-Box v2 でサポートする 6 つの AI エージェントの軽量 CLI 構成と Web UI 直結仕様"
status: "stable"
tags: ["agents", "freehand", "goose", "opencode", "openclaw", "dsh", "hermes"]
---

# 対応 6 エージェント比較

v2 では全 6 エージェントを軽量 CLI 単一ステージイメージとして提供し、Web UI を持つエージェントは `EXPOSE_WEB=1`（OpenShell `--expose` / `openshell.localhost` ルーティング）でホストのブラウザから直接操作します。

| エージェント | 特徴 | 起動コマンド (`cli_cmd`) | 固有 Landlock `read_only` | 固有 Landlock `read_write` | Web UI (`--expose`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **FreeHand** | Microsoft 製最小構成ハーネス（bash 1 本・自己編集コンテキスト・メーター） | `freehand` | `/opt/freehand-venv` | `~/.freehand` | `freehand web` 指定時 |
| **Goose** | Block 製エージェント（公式 CLI tarball・x86_64/ARM64 対応） | `goose session` | なし | `~/.config/goose` | `goose serve` (`3284`) |
| **OpenCode** | OSS コーディングエージェント（`@opencode/cli`） | `opencode` | なし | `~/.config/opencode`, `~/.local/share/opencode` | 任意 |
| **OpenClaw 2.0** | 自律エージェント（Node 24 + Control UI） | `/bin/start-openclaw.sh` | なし | `~/.openclaw` | `18789` |
| **DeepSeek Harness (`dsh`)** | Node 24 ベースのエージェントハーネス | `dsh` | `/opt/dsh` | `/opt/dsh/profiles`, `~/.dsh` | `4000` |
| **Hermes Agent** | Nous Research 製エージェント | `~/.local/bin/hermes` | `~/.local` | `~/.hermes` | なし |

## 使い分けの目安
- **フロンティアモデルでの自律作業**: FreeHand が薄いハーネス設計と OpenShell 境界隔離の相性に優れます。
- **小型・ローカル LLM での利用**: 既存ワークフロー支援を持つ Goose / OpenCode / Hermes のほうが安定します。
- **noVNC 仮想デスクトップが必要な場合**: 旧構成を凍結した `v1-docker-squid` タグを利用してください。

## ビルド・運用上の注意点
- **Hermes Agent のビルド方式**: 他の 5 エージェントがバージョン固定パッケージ／公式リリースアーカイブから構築されるのに対し、`docker/Dockerfile.hermes` は上流公式手順に従い `install.sh`（`curl | bash`）を実行しています。上流インストーラ側の変更影響を受ける可能性がある点に留意してください。
