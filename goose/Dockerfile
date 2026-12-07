# goose/Dockerfile
# ==========================================================
# Goose Agent Multi-Stage Dockerfile (Slim-by-Default / Multi-Arch)
# - --target cli (軽量標準): X11/noVNC/Electron なし、x86_64 / ARM64 対応
# - --target gui (オプショナル): Xfce4 + noVNC + Fcitx5 + Goose Desktop (.deb)
# ==========================================================

FROM debian:bookworm-slim AS cli

ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8

ARG TARGETARCH=amd64
ARG GOOSE_VERSION=1.59.1
ARG EXTRA_APT_PACKAGES=""

# 0. uv / uvx のマルチステージコピー
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# 1. CLI ベースツール + Goose 開発ツール・ランタイム
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    wget \
    ca-certificates \
    git \
    procps \
    htop \
    jq \
    ripgrep \
    bzip2 \
    unzip \
    zip \
    patch \
    tree \
    nano \
    less \
    build-essential \
    python3 \
    python3-pip \
    python3-venv \
    pipx \
    nodejs \
    npm \
    tmux \
    ${EXTRA_APT_PACKAGES} \
    && rm -rf /var/lib/apt/lists/*

# 2. 公式 Goose CLI バイナリのインストール (Electron 非依存・x86_64 / ARM64 対応)
RUN case "${TARGETARCH}" in \
      arm64|aarch64) GOOSE_ARCH="aarch64" ;; \
      *) GOOSE_ARCH="x86_64" ;; \
    esac \
    && curl -fsSL "https://github.com/block/goose/releases/download/v${GOOSE_VERSION}/goose-${GOOSE_ARCH}-unknown-linux-gnu.tar.gz" -o /tmp/goose-cli.tar.gz \
    && mkdir -p /tmp/goose-cli \
    && tar -xzf /tmp/goose-cli.tar.gz -C /tmp/goose-cli \
    && GOOSE_BIN="$(find /tmp/goose-cli -maxdepth 3 -type f -name goose | head -n 1)" \
    && install -m 0755 "${GOOSE_BIN}" /usr/local/bin/goose \
    && rm -rf /tmp/goose-cli /tmp/goose-cli.tar.gz

# 3. 非rootユーザーの作成
RUN groupadd -g 1000 sandboxuser \
    && useradd -m -u 1000 -g sandboxuser -s /bin/bash sandboxuser \
    && mkdir -p /home/sandboxuser/.config/goose /workspace /home/sandboxuser/.local/share/goose/sessions /home/sandboxuser/.local/state/goose/logs \
    && printf "set -g mouse on\nset -g default-terminal \"screen-256color\"\nset -s escape-time 0\n" > /home/sandboxuser/.tmux.conf \
    && su - sandboxuser -c "git config --global user.name 'Goose Agent' \
        && git config --global user.email 'goose@sandbox.local' \
        && git config --global --add safe.directory /workspace \
        && git config --global init.defaultBranch main" \
    && chown -R sandboxuser:sandboxuser /home/sandboxuser /workspace

# 4. CLI 実行スクリプトのコピー
COPY bin/start-goose.sh /bin/start-goose.sh
RUN chmod +x /bin/start-goose.sh

USER sandboxuser
WORKDIR /workspace

CMD ["/bin/bash"]
