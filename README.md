# Geese-in-the-Box (旧 Goose-in-the-Box): 複数AIエージェントのネットワーク隔離・監査サンドボックス基盤

[![CI Sandbox Egress & Audit Test](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml/badge.svg)](https://github.com/chottokun/Geese-in-the-Box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)
[![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

[English](README.en.md) | 日本語

## 📌 プロジェクト概要 (What is Geese-in-the-Box?)
**Geese-in-the-Box**（旧 Goose-in-the-Box）は、Goose、OpenCode、OpenClaw 2.0 などの自律型 AI エージェントを、安全に隔離・実行するための「Docker 隔離 + Squid 監査プロキシ基盤」です。AIエージェントの通信状況を監視しながら動作をさせることができます。

自律型AIエージェントに直接ホストの権限やネットワークを与えると、以下のようなリスクがあります。
- 未許可の外部サーバーへのデータ送信（情報漏洩）
- クレデンシャル（秘密鍵や API キー）の流出
- ホスト環境そのものへの侵害・破壊

Geese-in-the-Box は、これらのリスクをある程度解決し、エージェントが安全に思考・実行できる環境を提供します。また、通信を監視・管理・制御することもできます。

なお、本プロダクトは個人開発による実験的な取り組みで、高度なセキュリティ的評価を行ったプロダクトではありません。

---

## 🏛️ アーキテクチャ概要 (Architecture Overview)

本基盤のコンセプトは、**二重防御モデル (Defense in Depth)** です。

1. **L3/L4 ネットワーク隔離 (Docker `internal: true`)**:
   - AI エージェントは外部インターネットから完全に切り離された専用の内部ネットワークで動作します。
2. **L7 ホワイトリストプロキシ (Squid)**:
   - エージェントが外部と通信する際は、Squid プロキシを経由する必要があります。
   - 事前に許可されたドメイン（例: `api.openai.com`, `github.com`）のみ接続でき、それ以外はすべて `403 Forbidden` で遮断・監査されます。

### サポートエージェント一覧
- **Goose Agent** (Block社製 / CLI・GUI対応)
- **OpenCode** (オープンソース / ターミナル・GUI対応)
- **OpenClaw 2.0** (最新自律エージェント / ターミナル・GUI対応)
- **DeepSeek Harness (dsh)** (プラグイン型エージェントハーネス / ターミナル・GUI対応)
- **Hermes Agent** (Nous Research製 自己改善型エージェント / ターミナル・GUI対応)

---

## 🚀 直感的なクイックスタート (Quickstart in 3 Steps)

### Step 1: 初期設定
まずは `.env` ファイルを作成し、各種 API キーや設定を行います。
```bash
cp .env.example .env
```
> [!TIP]
> `.env` には OpenAI や Anthropic などの API キーを設定します。ローカルLLM (Ollama等) を使用する場合は不要です。
> ポート体系の詳細は [config/ports.env](config/ports.env) または [統合ポートマップ仕様書](docs/infrastructure/port_mappings.md) を参照してください。

### Step 2: 起動
Docker イメージをビルドし、エージェントを起動します。用途に合わせてコマンドを選択してください。

```bash
# 🌟 ビルド済みイメージを取得してすぐに開始する場合 (推奨・高速)
make pull

# ローカルで基本ビルドする場合 (Goose + プロキシ基盤)
make build

# 🌟 インタラクティブ CLI ランチャーで起動する (最も簡単)
make menu

# ターミナルで直接対話したい場合 (Goose CLI)
make session
```

**各エージェントの起動コマンド**:
- **Goose**:
  - ターミナル: `make session`
  - GUI (ブラウザ仮想デスクトップ): `make gui` (ポート: 6080)
  - アップグレード: `make upgrade-goose`
- **OpenCode**:
  - ビルド: `make build-opencode`
  - ターミナル: `make run-opencode`
  - GUI (ブラウザ仮想デスクトップ): `make run-opencode-gui` (ポート: 6081)
  - アップグレード: `make upgrade-opencode`
- **OpenClaw 2.0**:
  - ビルド: `make build-openclaw`
  - ターミナル: `make run-openclaw`
  - GUI (ブラウザ仮想デスクトップ): `make run-openclaw-gui` (ポート: 6082)
  - アップグレード: `make upgrade-openclaw`
- **DeepSeek Harness (`dsh`)**:
  - ビルド: `make build-dsh`
  - ターミナル: `make run-dsh`
  - GUI (ブラウザ仮想デスクトップ): `make run-dsh-gui` (ポート: 6083)
  - アップグレード: `make upgrade-dsh`
- **Hermes Agent**:
  - ビルド: `make build-hermes`
  - ターミナル: `make run-hermes`
  - GUI (ブラウザ仮想デスクトップ): `make run-hermes-gui` (ポート: 6084)
  - アップグレード: `make upgrade-hermes`

**エージェントの更新確認・一括アップグレード & イメージ取得**:
- **上流バージョンの確認**: `make check-updates`
- **最新バージョンの定義反映**: `make apply-updates`
- **ビルド済みイメージの取得 (GHCR)**: `make pull`
- **全エージェントの再ビルド**: `make upgrade-all`

**コンテナの再作成・リセット & 実行オプション**:
- **コンテナ破棄・強制再作成**: `make recreate` (既存コンテナを破棄してイメージから再生成)
- **キャッシュなし再ビルド**: `make rebuild`
- **全破棄・初期化**: `make clean-all` (全コンテナ・全ボリュームを削除)
- **コンテナ状態の保持 (`--rm` 制御)**: `RM=0 make <コマンド>` (終了時にコンテナを破棄せず保持して次回も継続可能。デフォルトは `RM=1` でクリーン自動破棄)
- **GPU 有効化**: `USE_GPU=1 make <コマンド>`

### Step 3: 操作・確認 (統合 UI)
エージェントが動作し始めたら、ブラウザから通信制御や監視、GUI操作が可能です。
- **コントロールパネル**: `http://localhost:6080/control/` （キルスイッチ・ホワイトリスト管理）
- **Dozzle (コンテナログ)**: `http://localhost:8080/`
- **仮想デスクトップ (noVNC)**:
  - Goose: `http://localhost:6080/vnc.html`
  - OpenCode: `http://localhost:6081/vnc.html`
  - OpenClaw 2.0: `http://localhost:6082/vnc.html`

---

## ✨ 主要機能紹介

### 🎛️ 統合コントロールパネル (`make control`)
Web UI からリアルタイムにホワイトリストの編集や通信ブロックが行えます。
![Geese-in-the-Box 統合コントロールパネル](docs/images/control-panel.png)
- 🔒 **緊急キルスイッチ**: ワンクリックでエージェントの全外部通信を即座に遮断。
- ⏳ **一時ホワイトリスト化**: 遮断された通信ログから 15分/1時間の一時許可を付与。

### 📊 監査・可観測性ダッシュボード
Squid の JSON ログを自動集計し、トラフィック量やアラート推移を可視化します。
![Geese-in-the-Box 監査・可観測性ダッシュボード](docs/images/audit-dashboard.png)
- **Web UI ダッシュボード**: `http://localhost:6080/report/`

### 🖥️ noVNC ブラウザデスクトップ環境
GUI エージェントの動作を視覚的に確認・介入できるブラウザ完結型の Xfce4 デスクトップ環境を内蔵しています（Goose: `:6080`、OpenCode: `:6081`、OpenClaw: `:6082`）。日本語入力 (Fcitx5) にも対応。詳細な起動コマンドやオプションについては、[CLI 使い方・運用ガイド](docs/domain/cli_guide.md) を参照してください。

- **Goose Desktop GUI**:
  ![Goose Desktop GUI](docs/images/goose-desktop.png)
- **OpenCode Desktop GUI**:
  ![OpenCode Desktop GUI](docs/images/opencode-desktop.png)
- **OpenClaw Desktop GUI**:
  ![OpenClaw Desktop GUI](docs/images/openclaw-desktop.png)

### 🔄 複数エージェント切り替え対応
一つの安全な基盤の上で、Goose、OpenCode、OpenClaw を並行運用したりすることが可能です。

### ⚡ 選択的 GPU (NVIDIA CUDA) パススルー
機械学習スクリプトや GPU を必要とするタスク向けに、ホストの NVIDIA GPU をオンデマンドでコンテナに割り当て可能です。安全のためデフォルトは CPU のみで動作します。
- **一時的に有効化**: コマンドの先頭に `USE_GPU=1` を付与（例: `USE_GPU=1 make session`, `USE_GPU=1 make run-opencode-gui`）
- **常時有効化**: `.env` に `USE_GPU=true` を設定

---

## 🧩 v2 機能: Slim ビルド・事後監査・OpenShell 0.1.11 運用

現行の Docker Compose（Squid + Nginx / noVNC 仮想デスクトップ）を維持したまま、用途に応じて以下を併用できます。

- **役割分担**:
  - **GUI / noVNC 仮想デスクトップ**: 現行 Docker Compose（`make gui`, `make run-*-gui`）を使用します。
  - **CLI / ループバック Web UI (`--expose`) / 厳格サンドボックス**: OpenShell 0.1.11 または Slim CLI ビルドを使用します。
- **検証済み Slim ビルド（全 6 エージェント対応）**:
  ```bash
  make build-verified AGENT=freehand PROFILE=minimal TARGET=cli
  # または直接スクリプトを実行
  ./bin/build-verified-image.sh --agent freehand --profile minimal --target cli
  ```
- **ワークスペース事後監査**:
  ```bash
  make audit-workspace
  ```
  非サンプルの `.git/hooks`、危険な `.git/config`、生シークレット漏洩を検査します。
- **OpenShell 0.1.11 運用**:
  - Gateway 設定例は [openshell/gateway.toml.example](openshell/gateway.toml.example)（Schema Version 2）を参照してください。
  - Provider 境界注入を利用する場合は、事前に `openshell profile` でプロバイダプロファイルをインポートしてください。
  - 起動・Web UI 直結（`EXPOSE_WEB=1` で `http://default--<sandbox>.openshell.localhost:<port>/` 公開）および E2E 検証:
    ```bash
    EXPOSE_WEB=1 ./openshell/run-agent.sh dsh
    ./openshell/verify-e2e.sh
    ```
- **FreeHand メータリング & 予算ガード**:
  - Control Panel は `POST /api/telemetry/freehand` および `FREEHAND_JOURNAL_PATH` から `kind == "model_call"` の数値項目のみを取り込み、`GET /metrics`（Prometheus 形式、既定無認証・`METRICS_REQUIRE_AUTH=true` で認証必須化可）を提供します。
  - `SESSION_COST_BUDGET_USD` または `SESSION_TOKEN_BUDGET`（`cost_usd: null` 時はトークン上限で評価）と `AUTO_KILLSWITCH_ON_BUDGET=true` で自動キルスイッチが動作します。

---

## 🛡️ セキュリティ境界 (Security Boundaries)

### 🟢 保証すること (Guarantees)
- エージェントコンテナから外部への直接通信の遮断 (Docker L3/L4 隔離)
- 許可されたドメイン以外の L7 (HTTP/HTTPS) 通信の遮断と監査記録 (Squid プロキシ)
- プロキシを経由しない不透明なバイパス通信の防止

### 🔴 スコープ外事項 (Non-Goals)
- エージェントが故意・悪意を持って難読化されたコードをホストにバインドされた `/workspace` 領域に書き込むことの防止 (ワークスペースはユーザー責任でレビューする必要があります)
- 許可されたホワイトリストドメイン (例: `github.com`) を悪用したデータの持ち出し手法 (DNSトンネリング等を除く)

---

## 📚 ドキュメント導線 (LLM-Wiki / Docs Navigation)

より詳細な技術アーキテクチャやドメイン知識については、内部の LLM-Wiki を参照してください。

- 📖 **[Geese-in-the-Box LLM-Wiki インデックス (docs/README.md)](docs/README.md)**
- [多層防御モデル (Architecture)](docs/architecture/isolation_model.md)
- [コントロールパネルの仕組み (Infrastructure)](docs/infrastructure/control_panel.md)
- [エージェント比較と並行運用 (Domain)](docs/domain/agents_comparison.md)

---

## ライセンス
本プロジェクトは [MIT License](LICENSE) の下で公開されています。
