"""Issue #24 (v2 最終仕上げ) の単体テスト。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "control-panel"))

from app import auth, telemetry  # noqa: E402
from app.backend import OpenShellBackend  # noqa: E402
from app.main import app  # noqa: E402


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_agent_specific_read_only_paths_and_policy_validation():
    """freehand / dsh / hermes のエージェント別 Landlock read_only パス生成を検証する。"""
    rp = _load_module("render_policy", "openshell/render-policy.py")
    vp = _load_module("validate_policy", "openshell/validate-policy.py")
    agents = rp.load_agents()

    expected = {
        "freehand": "/opt/freehand-venv",
        "dsh": "/opt/dsh",
        "hermes": "/home/sandboxuser/.local",
    }
    for agent_name, req_path in expected.items():
        pol = rp.build_policy(agent_name, agents[agent_name], "default")
        ro = pol["filesystem_policy"]["read_only"]
        assert req_path in ro, f"{agent_name} の read_only に {req_path} が含まれていません"
        assert "/opt" not in ro, "全エージェントへ一括 /opt は許可しないこと"
        assert vp.validate_policy_dict(pol, agent_name) == []

    # 他のエージェントへ不要パスが漏れていないこと
    goose_ro = rp.build_policy("goose", agents["goose"], "default")["filesystem_policy"]["read_only"]
    assert "/opt/freehand-venv" not in goose_ro


def test_remove_domain_uses_remove_rule_by_default():
    """OpenShellBackend.remove_domain がデフォルトで --remove-rule cp_<domain> を呼ぶことを検証する。"""
    backend = OpenShellBackend(sandbox_name="sb1", cli_bin="openshell")
    calls: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=30):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    with patch("app.backend.subprocess.run", side_effect=fake_run):
        ok, _ = backend.remove_domain("example.com")

    assert ok
    assert calls[0] == ["openshell", "policy", "update", "sb1", "--remove-rule", "cp_example_com", "--wait"]


def test_telemetry_journal_ingestion_and_secret_exclusion(tmp_path: Path, monkeypatch):
    """journal.jsonl 読み込みと POST 取り込みで model_call 以外の本文・出力が除外されることを検証する。"""
    telemetry.reset_telemetry_store()
    journal_file = tmp_path / "journal.jsonl"
    secret_prompt = "SECRET_PROMPT_DO_NOT_LEAK"
    secret_output = "SECRET_TOOL_OUTPUT_DO_NOT_LEAK"
    records = [
        {"ts": 100.1, "turn": 1, "kind": "reasoning", "text": secret_prompt},
        {
            "ts": 100.2,
            "turn": 1,
            "kind": "model_call",
            "request": 1,
            "model": "local-model",
            "input_tokens": 120,
            "cached_tokens": 20,
            "cache_write_tokens": 0,
            "output_tokens": 30,
            "reasoning_tokens": 10,
            "cost_usd": None,
            "latency_s": 1.25,
        },
        {"ts": 100.3, "turn": 1, "kind": "tool_result", "tool": "bash", "exit_code": 0, "output": secret_output},
        {"ts": 100.4, "turn": 1, "kind": "assistant", "text": secret_prompt},
    ]
    journal_file.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    monkeypatch.setenv("FREEHAND_JOURNAL_PATH", str(journal_file))
    monkeypatch.setenv("SESSION_COST_BUDGET_USD", "0")
    monkeypatch.setenv("SESSION_TOKEN_BUDGET", "0")
    monkeypatch.setenv("METRICS_REQUIRE_AUTH", "false")
    monkeypatch.setattr(auth, "IS_AUTH_ENABLED", False)

    client = TestClient(app)
    res_sum = client.get("/api/telemetry/summary")
    assert res_sum.status_code == 200
    body = res_sum.json()
    assert body["total_calls"] == 1
    assert body["input_tokens"] == 120
    assert body["output_tokens"] == 30
    assert body["total_tokens"] == 150
    assert body["total_cost_usd"] == 0.0
    assert secret_prompt not in res_sum.text
    assert secret_output not in res_sum.text

    # POST 経由の追加取り込み (cost_usd あり + reasoning 無視)
    res_post = client.post(
        "/api/telemetry/freehand",
        json={
            "records": [
                {"ts": 101.0, "turn": 2, "kind": "assistant", "text": secret_prompt},
                {
                    "ts": 101.1,
                    "turn": 2,
                    "kind": "model_call",
                    "request": 2,
                    "model": "cloud-model",
                    "input_tokens": 50,
                    "cached_tokens": 0,
                    "cache_write_tokens": 0,
                    "output_tokens": 25,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.015,
                    "latency_s": 0.5,
                },
            ]
        },
    )
    assert res_post.status_code == 200
    post_data = res_post.json()
    assert post_data["ingested"] == 1
    assert post_data["ignored"] == 1
    assert post_data["summary"]["total_calls"] == 2
    assert post_data["summary"]["total_cost_usd"] == 0.015

    # Prometheus /metrics (無認証)
    res_metrics = client.get("/metrics")
    assert res_metrics.status_code == 200
    assert "freehand_model_calls_total 2" in res_metrics.text
    assert "freehand_input_tokens_total 170" in res_metrics.text
    assert "freehand_budget_exceeded 0" in res_metrics.text


def test_budget_and_token_killswitch_and_metrics_auth(tmp_path: Path, monkeypatch):
    """コスト/トークン上限超過時の自動キルスイッチと METRICS_REQUIRE_AUTH を検証する。"""
    telemetry.reset_telemetry_store()
    data_dir = tmp_path / "data"
    logs_dir = tmp_path / "logs"
    data_dir.mkdir()
    logs_dir.mkdir()
    (data_dir / "whitelist.txt").write_text(".openai.com\n", encoding="utf-8")

    monkeypatch.delenv("FREEHAND_JOURNAL_PATH", raising=False)
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("LOGS_DIR", str(logs_dir))
    monkeypatch.setenv("CONTROL_BACKEND", "squid")
    monkeypatch.setenv("SESSION_TOKEN_BUDGET", "100")
    monkeypatch.setenv("AUTO_KILLSWITCH_ON_BUDGET", "true")
    monkeypatch.setattr(auth, "IS_AUTH_ENABLED", False)

    client = TestClient(app)
    with patch("app.telemetry.reconfigure_squid", return_value=(True, "ok")) as mock_squid:
        res = client.post(
            "/api/telemetry/freehand",
            json={
                "ts": 200.0,
                "turn": 1,
                "kind": "model_call",
                "request": 1,
                "model": "local-model",
                "input_tokens": 80,
                "output_tokens": 40,
                "cost_usd": None,
                "latency_s": 0.8,
            },
        )
    assert res.status_code == 200
    assert res.json()["summary"]["budget_exceeded"] is True
    assert res.json()["summary"]["auto_killswitch_triggered"] is True
    assert mock_squid.called
    assert "# ALL BLOCKED" in (data_dir / "whitelist.txt").read_text(encoding="utf-8")

    # METRICS_REQUIRE_AUTH=true かつ認証有効時は 401
    monkeypatch.setenv("METRICS_REQUIRE_AUTH", "true")
    monkeypatch.setattr(auth, "IS_AUTH_ENABLED", True)
    res_unauth = client.get("/metrics")
    assert res_unauth.status_code == 401


def test_control_panel_ui_and_makefile_agent_support():
    """UI に OpenShell/テレメトリタブが存在し、Makefile が AGENT 変数を受け付けることを検証する。"""
    html = (REPO_ROOT / "control-panel" / "app" / "static" / "index.html").read_text(encoding="utf-8")
    js = (REPO_ROOT / "control-panel" / "app" / "static" / "app.js").read_text(encoding="utf-8")
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")

    assert 'id="tab-openshell"' in html
    assert 'id="tabBtnOpenshell"' in html
    assert "/api/openshell/denied" in js
    assert "/api/telemetry/summary" in js
    assert "tempAllowDomain" not in js, "存在しない tempAllowDomain 呼び出しが残っています"
    assert 'data-mins="15" onclick="handleQuickAllow(this)"' in js
    assert "AGENT ?=" in makefile
