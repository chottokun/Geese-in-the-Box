"""v2 基盤 (Slim-by-Default CLI ビルド・プロファイル・事後監査) の単体テスト。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_dockerfile_freehand_cli_is_slim_and_non_root():
    """Dockerfile.freehand が GUI 非依存の単一 cli ステージ・SBOM 生成・非 root・独立 FREEHAND_HOME を満たすことを検証する。"""
    dockerfile = REPO_ROOT / "docker" / "Dockerfile.freehand"
    assert dockerfile.exists(), "docker/Dockerfile.freehand が見つかりません"

    text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim-bookworm AS cli" in text
    assert "FROM cli AS gui" not in text

    commands_only = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#")).lower()
    for gui_pkg in ("xfce4", "xvfb", "x11vnc", "novnc", "websockify", "fcitx5", "electron"):
        assert gui_pkg not in commands_only, f"Dockerfile.freehand に GUI 依存 '{gui_pkg}' が含まれています"

    assert "/opt/sbom/python-packages.json" in text
    assert "pip-audit" in text
    assert "EXTRA_APT_PACKAGES" in text
    assert "EXTRA_PIP_PACKAGES" in text
    assert "FREEHAND_HOME=/home/sandboxuser/.freehand" in text
    assert "USER sandboxuser" in text


def test_profiles_yaml_validity():
    """profiles/*.yaml が妥当なスキーマであることを検証する。"""
    for name in ("minimal", "python-data"):
        path = REPO_ROOT / "profiles" / f"{name}.yaml"
        assert path.exists(), f"{path} が見つかりません"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert data.get("name") == name
        assert data.get("dockerfile") == "docker/Dockerfile.freehand"
        assert data.get("default_target") == "cli"
        assert isinstance(data.get("apt_packages"), list)
        assert isinstance(data.get("pip_packages"), list)


def test_build_verified_image_syntax_and_dry_run():
    """build-verified-image.sh の構文および --dry-run (cli のみ許可) を検証する。"""
    builder = REPO_ROOT / "bin" / "build-verified-image.sh"
    assert builder.exists()
    res = subprocess.run(["bash", "-n", str(builder)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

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
    assert res_gui.returncode == 2


def test_audit_workspace_clean_and_detections(tmp_path: Path):
    """audit-workspace.py の正常系と異常系 (hooks / config / secret) を検証する。"""
    audit_script = REPO_ROOT / "bin" / "audit-workspace.py"
    assert audit_script.exists()

    clean_ws = tmp_path / "clean_ws"
    (clean_ws / ".git" / "hooks").mkdir(parents=True)
    (clean_ws / ".git" / "hooks" / "post-checkout.sample").write_text("#!/bin/sh\n", encoding="utf-8")
    (clean_ws / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (clean_ws / "README.md").write_text("hello\n", encoding="utf-8")

    res_clean = subprocess.run([sys.executable, str(audit_script), str(clean_ws)], capture_output=True, text=True)
    assert res_clean.returncode == 0, res_clean.stdout + res_clean.stderr

    hook_ws = tmp_path / "hook_ws"
    (hook_ws / ".git" / "hooks").mkdir(parents=True)
    (hook_ws / ".git" / "hooks" / "post-checkout").write_text("#!/bin/sh\necho pwn\n", encoding="utf-8")
    res_hook = subprocess.run([sys.executable, str(audit_script), str(hook_ws)], capture_output=True, text=True)
    assert res_hook.returncode == 1
    assert "git_hook" in res_hook.stdout

    cfg_ws = tmp_path / "cfg_ws"
    (cfg_ws / ".git").mkdir(parents=True)
    (cfg_ws / ".git" / "config").write_text("[core]\n\tfsmonitor = /tmp/evil.sh\n", encoding="utf-8")
    res_cfg = subprocess.run([sys.executable, str(audit_script), str(cfg_ws)], capture_output=True, text=True)
    assert res_cfg.returncode == 1
    assert "git_config" in res_cfg.stdout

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
