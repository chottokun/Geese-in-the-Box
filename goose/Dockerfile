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
COPY bin/test-egress.sh /bin/test-egress.sh
COPY bin/start-goose.sh /bin/start-goose.sh
RUN chmod +x /bin/test-egress.sh /bin/start-goose.sh

USER sandboxuser
WORKDIR /workspace

CMD ["/bin/bash"]

# ==========================================================
# オプショナル GUI オーバーレイ (--target gui)
# ==========================================================
FROM cli AS gui

USER root

ARG TARGETARCH=amd64
ARG GOOSE_VERSION=1.59.1

RUN apt-get update && apt-get install -y --no-install-recommends \
    zenity \
    xvfb \
    xfce4 \
    xfce4-terminal \
    dbus-x11 \
    dbus \
    x11vnc \
    novnc \
    websockify \
    fonts-noto-cjk \
    fonts-noto-color-emoji \
    fcitx5 \
    fcitx5-mozc \
    fcitx5-frontend-gtk2 \
    fcitx5-frontend-gtk3 \
    fcitx5-frontend-qt5 \
    && rm -rf /var/lib/apt/lists/*

# 公式 Goose Desktop GUI (.deb) のインストール + --no-sandbox ラッパー
RUN case "${TARGETARCH}" in \
      arm64|aarch64) DEB_ARCH="arm64" ;; \
      *) DEB_ARCH="amd64" ;; \
    esac \
    && curl -fsSL "https://github.com/block/goose/releases/download/v${GOOSE_VERSION}/goose_${GOOSE_VERSION}_${DEB_ARCH}.deb" -o /tmp/goose.deb \
    && apt-get update \
    && apt-get install -y --no-install-recommends /tmp/goose.deb \
    && rm -f /tmp/goose.deb \
    && rm -rf /var/lib/apt/lists/* \
    && if [ -f /usr/lib/goose/Goose ]; then \
         mv /usr/lib/goose/Goose /usr/lib/goose/Goose.real \
         && printf '#!/bin/bash\nexport GTK_IM_MODULE=fcitx\nexport QT_IM_MODULE=fcitx\nexport XMODIFIERS=@im=fcitx\nexec /usr/lib/goose/Goose.real --no-sandbox --enable-features=UseOzonePlatform --ozone-platform=x11 --enable-wayland-ime "$@"\n' > /usr/lib/goose/Goose \
         && chmod +x /usr/lib/goose/Goose \
         && ln -sf /usr/lib/goose/Goose /usr/local/bin/goose-desktop; \
       fi

RUN mkdir -p /home/sandboxuser/Desktop /home/sandboxuser/.config/fcitx5 \
    && if [ -f /usr/share/applications/goose.desktop ]; then \
        cp /usr/share/applications/goose.desktop /home/sandboxuser/Desktop/; \
        sed -i 's|Exec=/usr/lib/goose/Goose %U|Exec=/usr/lib/goose/Goose --no-sandbox %U|g' /home/sandboxuser/Desktop/goose.desktop; \
        chmod +x /home/sandboxuser/Desktop/goose.desktop; \
    fi \
    && printf "[Groups/0]\nName=Default\nDefault Layout=jp\nDefaultIM=mozc\n\n[Groups/0/Items/0]\nName=keyboard-jp\nLayout=\n\n[Groups/0/Items/1]\nName=mozc\nLayout=\n\n[GroupOrder]\n0=Default\n" > /home/sandboxuser/.config/fcitx5/profile \
    && chown -R sandboxuser:sandboxuser /home/sandboxuser/.config /home/sandboxuser/Desktop

COPY bin/lib/desktop-common.sh /bin/lib/desktop-common.sh
COPY bin/start-desktop.sh /bin/start-desktop.sh
RUN chmod +x /bin/lib/desktop-common.sh /bin/start-desktop.sh

USER sandboxuser
WORKDIR /workspace

CMD ["/bin/bash"]
