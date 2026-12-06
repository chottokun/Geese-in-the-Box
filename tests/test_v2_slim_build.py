"""v2 基盤 (Slim-by-Default マルチステージビルド・プロファイル・事後監査) の単体テスト。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_dockerfile_stages(path: Path) -> tuple[str, str]:
    """Dockerfile.freehand を cli ステージと gui ステージに分割して返す。"""
    text = path.read_text(encoding="utf-8")
    marker = "FROM cli AS gui"
    assert marker in text, "Dockerfile.freehand に 'FROM cli AS gui' ステージが存在しません"
    cli_part, gui_part = text.split(marker, maxsplit=1)
    return cli_part, marker + gui_part


def test_dockerfile_freehand_cli_is_slim_and_non_root():
    """cli ステージが GUI 非依存・SBOM 生成・非 root・独立 FREEHAND_HOME を満たすことを検証する。"""
    dockerfile = REPO_ROOT / "docker" / "Dockerfile.freehand"
    assert dockerfile.exists(), "docker/Dockerfile.freehand が見つかりません"

    cli_stage, _ = _read_dockerfile_stages(dockerfile)
    assert "FROM python:3.12-slim-bookworm AS cli" in cli_stage

    cli_commands_only = "\n".join(
        line for line in cli_stage.splitlines() if not line.lstrip().startswith("#")
    ).lower()
    for gui_pkg in ("xfce4", "xvfb", "x11vnc", "novnc", "websockify", "fcitx5", "electron"):
        assert gui_pkg not in cli_commands_only, f"cli ステージに GUI 依存 '{gui_pkg}' が含まれています"

    assert "/opt/sbom/python-packages.json" in cli_stage
    assert "pip-audit" in cli_stage
    assert "EXTRA_APT_PACKAGES" in cli_stage
    assert "EXTRA_PIP_PACKAGES" in cli_stage
    assert "FREEHAND_HOME=/home/sandboxuser/.freehand" in cli_stage
    assert "USER sandboxuser" in cli_stage


def test_dockerfile_freehand_gui_contains_desktop_scripts():
    """gui ステージが desktop-common.sh と start-freehand-desktop.sh を内包することを検証する。"""
    dockerfile = REPO_ROOT / "docker" / "Dockerfile.freehand"
    _, gui_stage = _read_dockerfile_stages(dockerfile)

    assert "FROM cli AS gui" in gui_stage
    assert "COPY bin/lib/desktop-common.sh /bin/lib/desktop-common.sh" in gui_stage
    assert "COPY bin/start-freehand-desktop.sh /bin/start-freehand-desktop.sh" in gui_stage
    for pkg in ("xvfb", "xfce4", "novnc", "fcitx5"):
        assert pkg in gui_stage
    assert "USER sandboxuser" in gui_stage


def test_profiles_yaml_validity():
    """profiles/*.yaml が妥当なスキーマであることを検証する。"""
    for name in ("minimal", "python-data"):
        path = REPO_ROOT / "profiles" / f"{name}.yaml"
        assert path.exists(), f"{path} が見つかりません"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert data.get("name") == name
        assert data.get("dockerfile") == "docker/Dockerfile.freehand"
        assert data.get("default_target") in ("cli", "gui")
        assert isinstance(data.get("apt_packages"), list)
        assert isinstance(data.get("pip_packages"), list)


def test_build_verified_image_syntax_and_dry_run():
    """build-verified-image.sh と start-freehand-desktop.sh の構文および --dry-run を検証する。"""
    for script_rel in ("bin/build-verified-image.sh", "bin/start-freehand-desktop.sh"):
        script = REPO_ROOT / script_rel
        assert script.exists(), f"{script_rel} が見つかりません"
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert res.returncode == 0, f"{script_rel} の構文エラー:\n{res.stderr}"

    builder = REPO_ROOT / "bin" / "build-verified-image.sh"
    res_cli = subprocess.run(
        [str(builder), "--profile", "minimal", "--dry-run"],
        capture_output=True,
        text=True,
    )
    assert res_cli.returncode == 0, res_cli.stderr
    assert "--target cli" in res_cli.stdout

    res_gui = subprocess.run(
        [str(builder), "--profile", "python-data", "--target", "gui", "--dry-run"],
        capture_output=True,
        text=True,
    )
    assert res_gui.returncode == 0, res_gui.stderr
    assert "--target gui" in res_gui.stdout
    assert "numpy" in res_gui.stdout


def test_audit_workspace_clean_and_detections(tmp_path: Path):
    """audit-workspace.py の正常系と異常系 (hooks / config / secret) を検証する。"""
    audit_script = REPO_ROOT / "bin" / "audit-workspace.py"
    assert audit_script.exists()

    # 1. 正常系: 通常ファイルと .sample hook のみ -> exit 0
    clean_ws = tmp_path / "clean_ws"
    (clean_ws / ".git" / "hooks").mkdir(parents=True)
    (clean_ws / ".git" / "hooks" / "post-checkout.sample").write_text("#!/bin/sh\n", encoding="utf-8")
    (clean_ws / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (clean_ws / "README.md").write_text("hello\n", encoding="utf-8")

    res_clean = subprocess.run([sys.executable, str(audit_script), str(clean_ws)], capture_output=True, text=True)
    assert res_clean.returncode == 0, res_clean.stdout + res_clean.stderr

    # 2. 異常系 (非サンプル git hook) -> exit 1
    hook_ws = tmp_path / "hook_ws"
    (hook_ws / ".git" / "hooks").mkdir(parents=True)
    (hook_ws / ".git" / "hooks" / "post-checkout").write_text("#!/bin/sh\necho pwn\n", encoding="utf-8")
    res_hook = subprocess.run([sys.executable, str(audit_script), str(hook_ws)], capture_output=True, text=True)
    assert res_hook.returncode == 1
    assert "git_hook" in res_hook.stdout

    # 3. 異常系 (危険な git config) -> exit 1
    cfg_ws = tmp_path / "cfg_ws"
    (cfg_ws / ".git").mkdir(parents=True)
    (cfg_ws / ".git" / "config").write_text("[core]\n\tfsmonitor = /tmp/evil.sh\n", encoding="utf-8")
    res_cfg = subprocess.run([sys.executable, str(audit_script), str(cfg_ws)], capture_output=True, text=True)
    assert res_cfg.returncode == 1
    assert "git_config" in res_cfg.stdout

    # 4. 異常系 (生シークレット漏洩) -> exit 1 かつ生値が標準出力に含まれない
    sec_ws = tmp_path / "sec_ws"
    sec_ws.mkdir(parents=True)
    dummy_secret = "sk-testsecretvalue1234567890abcdef"
    (sec_ws / "leak.txt").write_text(f"API_KEY={dummy_secret}\n", encoding="utf-8")
    res_sec = subprocess.run([sys.executable, str(audit_script), str(sec_ws)], capture_output=True, text=True)
    assert res_sec.returncode == 1
    assert "secret_leak" in res_sec.stdout
    assert dummy_secret not in res_sec.stdout


def test_makefile_and_ci_contain_v2_targets():
    """Makefile と agent-images.yml に v2 ターゲットが定義されていることを検証する。"""
    makefile_text = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert "build-verified:" in makefile_text
    assert "audit-workspace:" in makefile_text

    ci_data = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "agent-images.yml").read_text(encoding="utf-8"))
    matrix = ci_data["jobs"]["build-and-verify"]["strategy"]["matrix"]["include"]
    names = [item["name"] for item in matrix]
    assert "freehand-agent" in names
    fh_entry = next(item for item in matrix if item["name"] == "freehand-agent")
    assert fh_entry["dockerfile"] == "docker/Dockerfile.freehand"
    assert fh_entry["target"] == "cli"
    assert fh_entry["smoke_cmd"] == "freehand --help"
    assert os.access(REPO_ROOT / "bin" / "build-verified-image.sh", os.X_OK)
