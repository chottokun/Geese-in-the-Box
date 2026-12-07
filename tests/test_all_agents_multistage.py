import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

AGENT_DOCKERFILES = {
    "goose": "goose/Dockerfile",
    "opencode": "docker/Dockerfile.opencode",
    "openclaw": "docker/Dockerfile.openclaw",
    "dsh": "docker/Dockerfile.dsh",
    "hermes": "docker/Dockerfile.hermes",
    "freehand": "docker/Dockerfile.freehand",
}

FORBIDDEN_IN_CLI_STAGE = (
    "xfce4",
    "x11vnc",
    "novnc",
    "fcitx5",
    "chromium",
    "firefox-esr",
    ".deb",
)


def test_all_6_dockerfiles_have_clean_cli_and_gui_stages():
    for agent, rel in AGENT_DOCKERFILES.items():
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "AS cli" in text, f"{rel} に AS cli ステージがありません"
        assert "FROM cli AS gui" in text, f"{rel} に FROM cli AS gui ステージがありません"

        cli_part, gui_part = text.split("FROM cli AS gui", 1)
        cli_code = "\n".join(line for line in cli_part.splitlines() if not line.lstrip().startswith("#"))
        for token in FORBIDDEN_IN_CLI_STAGE:
            assert token not in cli_code, f"{agent} ({rel}) の cli ステージに GUI 依存 '{token}' が混入しています"

        assert "COPY bin/lib/desktop-common.sh /bin/lib/desktop-common.sh" in gui_part, (
            f"{agent} ({rel}) の gui ステージに desktop-common.sh が内包されていません"
        )


def test_build_verified_image_supports_all_6_agents_dry_run():
    script = str(REPO_ROOT / "bin" / "build-verified-image.sh")
    for agent, expected_df in AGENT_DOCKERFILES.items():
        res = subprocess.run(
            ["/bin/bash", script, "--agent", agent, "--profile", "minimal", "--target", "cli", "--dry-run"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"{agent} dry-run 失敗: {res.stderr}"
        assert expected_df in res.stdout, f"{agent} の dry-run 出力に {expected_df} が含まれません"
        assert f"geese-{agent}:minimal-cli" in res.stdout
