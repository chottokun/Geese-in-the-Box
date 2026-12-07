"""Issue #33 (v2.0.1 日常運用安全機構ギャップ解消) の単体テスト。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "control-panel"))

from app import audit, killswitch, storage, telemetry, temp_whitelist, whitelist  # noqa: E402
from app.backend import OpenShellBackend  # noqa: E402


def test_control_panel_default_data_and_logs_dir_are_repo_relative():
    """DATA_DIR / LOGS_DIR の既定値が /app/data ではなくリポジトリ内パスであることを検証する。"""
    expected_data = str(REPO_ROOT / "data")
    expected_logs = str(REPO_ROOT / "logs")
    for mod in (storage, killswitch, whitelist, temp_whitelist):
        assert mod._DEFAULT_DATA_DIR == expected_data
    assert telemetry._DEFAULT_DATA_DIR == expected_data
    assert audit._DEFAULT_LOGS_DIR == expected_logs


def test_openshell_backend_unblock_all_uses_last_policy_fallback(tmp_path: Path, monkeypatch):
    """OPENSHELL_BASE_POLICY 未設定時に DATA_DIR/last-policy-<sandbox>.yaml へフォールバックすることを検証する。"""
    policy_file = tmp_path / "last-policy-my-sb.yaml"
    policy_file.write_text("version: 1\n", encoding="utf-8")

    monkeypatch.delenv("OPENSHELL_BASE_POLICY", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    backend = OpenShellBackend(sandbox_name="my-sb", base_policy_path="", cli_bin="openshell")
    recorded: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=30):
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    with patch("app.backend.subprocess.run", side_effect=fake_run):
        ok, _ = backend.unblock_all()

    assert ok
    assert recorded[0] == ["openshell", "policy", "set", "my-sb", "--policy", str(policy_file)]


def test_openshell_backend_block_all_preserves_filesystem_policy(tmp_path: Path, monkeypatch):
    """block_all() が last-policy の filesystem_policy (read_only 等) を保持しつつ network_policies のみ空にすることを検証する。"""
    import yaml

    policy_file = tmp_path / "last-policy-fh-sb.yaml"
    policy_file.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "filesystem_policy": {"read_only": ["/usr", "/opt/freehand-venv"], "read_write": ["/workspace"]},
                "landlock": {"compatibility": "best_effort"},
                "network_policies": {"openai_api": {"name": "openai_api", "endpoints": [{"host": "api.openai.com", "port": 443}]}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENSHELL_BASE_POLICY", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    backend = OpenShellBackend(sandbox_name="fh-sb", base_policy_path="", cli_bin="openshell")
    captured_yaml: list[dict] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=30):
        idx = cmd.index("--policy") + 1
        captured_yaml.append(yaml.safe_load(Path(cmd[idx]).read_text(encoding="utf-8")))
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    with patch("app.backend.subprocess.run", side_effect=fake_run):
        ok, _ = backend.block_all()

    assert ok
    assert "/opt/freehand-venv" in captured_yaml[0]["filesystem_policy"]["read_only"]
    assert captured_yaml[0]["network_policies"] == {}


@pytest.mark.asyncio
async def test_telemetry_budget_watcher_loop_triggers_killswitch_without_http(tmp_path: Path, monkeypatch):
    """HTTP リクエストなしでも telemetry_budget_watcher_loop が予算超過を検知して自動キルスイッチを発動すること。"""
    telemetry.reset_telemetry_store()
    data_dir = tmp_path / "data"
    logs_dir = tmp_path / "logs"
    data_dir.mkdir()
    logs_dir.mkdir()
    (data_dir / "whitelist.txt").write_text(".openai.com\n", encoding="utf-8")

    journal_file = tmp_path / "journal.jsonl"
    journal_file.write_text(
        json.dumps(
            {
                "ts": 300.0,
                "turn": 1,
                "kind": "model_call",
                "request": 1,
                "model": "local-model",
                "input_tokens": 90,
                "output_tokens": 30,
                "cost_usd": None,
                "latency_s": 0.4,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("LOGS_DIR", str(logs_dir))
    monkeypatch.setenv("FREEHAND_JOURNAL_PATH", str(journal_file))
    monkeypatch.setenv("SESSION_TOKEN_BUDGET", "100")
    monkeypatch.setenv("AUTO_KILLSWITCH_ON_BUDGET", "true")

    with patch("app.telemetry.OpenShellBackend.block_all", return_value=(True, "ok")) as mock_block:
        task = asyncio.create_task(telemetry.telemetry_budget_watcher_loop(interval_seconds=0.05))
        try:
            for _ in range(20):
                if mock_block.called:
                    break
                await asyncio.sleep(0.05)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    assert mock_block.called
    assert "# ALL BLOCKED" in (data_dir / "whitelist.txt").read_text(encoding="utf-8")


def test_run_agent_sh_dry_run_no_persist_and_has_audit_hook():
    """run-agent.sh が DRY_RUN=1 時に last-policy を作らず、終了時 audit-workspace.py フックを持つことを検証する。"""
    run_sh = REPO_ROOT / "openshell" / "run-agent.sh"
    text = run_sh.read_text(encoding="utf-8")
    assert "audit-workspace.py" in text
    assert "SKIP_AUDIT" in text
    assert "last-policy-" in text

    res = subprocess.run(
        [str(run_sh), "freehand"],
        env=dict(os.environ, DRY_RUN="1", SANDBOX_NAME="dry-v201-test"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert not (REPO_ROOT / "data" / "last-policy-dry-v201-test.yaml").exists()


def test_unused_llm_pricing_removed():
    """未使用の config/llm-pricing.json が削除されていることを検証する。"""
    assert not (REPO_ROOT / "config" / "llm-pricing.json").exists()


def test_start_openclaw_supports_gemini_api_key_and_chmod_600():
    """start-openclaw.sh が GEMINI_API_KEY と GOOGLE_API_KEY の双方を受け付け、openclaw.json を 0600 保護すること。"""
    text = (REPO_ROOT / "bin" / "start-openclaw.sh").read_text(encoding="utf-8")
    assert "GEMINI_API_KEY" in text
    assert "GOOGLE_API_KEY" in text
    assert "os.chmod(config_path, 0o600)" in text
