import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "control-panel")))

from app import audit, backend, killswitch, temp_whitelist, whitelist
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    logs_dir = tmp_path / "logs"
    data_dir.mkdir()
    logs_dir.mkdir()

    wl_file = str(data_dir / "whitelist.txt")
    bak_file = str(data_dir / ".whitelist.txt.bak")
    temp_file = str(data_dir / ".temp_whitelist.json")
    audit_file = str(logs_dir / "control-panel-audit.json")
    ocsf_file = str(logs_dir / "openshell-ocsf.jsonl")
    meter_file = str(logs_dir / "freehand-meter.jsonl")

    with open(wl_file, "w", encoding="utf-8") as f:
        f.write(".openai.com\n")

    monkeypatch.setattr(whitelist, "WHITELIST_FILE", wl_file)
    monkeypatch.setattr(killswitch, "WHITELIST_FILE", wl_file)
    monkeypatch.setattr(killswitch, "BACKUP_FILE", bak_file)
    monkeypatch.setattr(temp_whitelist, "WHITELIST_FILE", wl_file)
    monkeypatch.setattr(temp_whitelist, "TEMP_WHITELIST_FILE", temp_file)
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_file)
    monkeypatch.setenv("OPENSHELL_OCSF_LOG", ocsf_file)
    monkeypatch.setenv("FREEHAND_METER_LOG", meter_file)
    monkeypatch.setenv("CONTROL_BACKEND", "squid")
    monkeypatch.delenv("CONTROL_PANEL_PASSWORD", raising=False)
    monkeypatch.delenv("TELEMETRY_INGEST_TOKEN", raising=False)
    monkeypatch.delenv("ALERT_WEBHOOK_TOKEN", raising=False)
    monkeypatch.delenv("SESSION_COST_BUDGET_USD", raising=False)
    monkeypatch.delenv("AUTO_KILLSWITCH_ON_BUDGET", raising=False)

    return TestClient(app)


def test_openshell_backend_commands():
    recorded = []

    def fake_runner(cmd):
        recorded.append(cmd)
        return 0, "ok"

    os_be = backend.OpenShellBackend(sandbox_name="fh-1", base_policy_path="", runner=fake_runner)

    r_allow = os_be.allow_domain(".api.github.com", temporary=True)
    assert r_allow.ok is True
    assert recorded[-1] == [
        "openshell",
        "policy",
        "update",
        "fh-1",
        "--rule-name",
        "geese_wl_api_github_com",
        "--allow-host",
        "api.github.com",
        "--port",
        "443",
    ]

    r_revoke = os_be.revoke_domain(".api.github.com")
    assert r_revoke.ok is True
    assert recorded[-1] == [
        "openshell",
        "policy",
        "update",
        "fh-1",
        "--remove-rule",
        "geese_wl_api_github_com",
    ]

    r_block = os_be.apply_block_all()
    assert r_block.ok is True
    assert recorded[-1] == ["openshell", "policy", "update", "fh-1", "--clear-network-policies"]


def test_hybrid_backend_dispatches_both(monkeypatch):
    monkeypatch.setattr(backend, 'reconfigure_squid', lambda: (True, 'squid-ok'))
    recorded = []
    os_be = backend.OpenShellBackend(
        sandbox_name="fh-hyb",
        base_policy_path="",
        runner=lambda cmd: (recorded.append(cmd) or 0, "os-ok"),
    )
    hyb = backend.HybridBackend(squid=backend.SquidBackend(), openshell=os_be)
    res = hyb.allow_domain("pypi.org")
    assert res.ok is True
    assert res.backend == "hybrid"
    assert len(recorded) == 1


def test_telemetry_ingest_summary_and_prometheus_metrics(client):
    r1 = client.post(
        "/api/telemetry/ocsf",
        json={
            "events": [
                {
                    "sandbox_id": "fh-1",
                    "disposition": "DENIED",
                    "binary": "/usr/bin/curl",
                    "destination": "evil.example.com:443",
                    "reason": "transparent_tcp_policy_denied",
                },
                {
                    "sandbox_id": "fh-1",
                    "disposition": "ALLOWED",
                    "binary": "/opt/freehand-venv/bin/python",
                    "destination": "api.openai.com:443",
                    "reason": "policy_allowed",
                },
            ]
        },
    )
    assert r1.status_code == 200
    assert r1.json()["ingested"] == 2

    r2 = client.post(
        "/api/telemetry/freehand",
        json={
            "turns": [
                {
                    "session_id": "s1",
                    "turn": 1,
                    "model": "gpt-5.2",
                    "provider": "openai",
                    "input_tokens": 1000,
                    "output_tokens": 200,
                    "cached_tokens": 800,
                    "cost_usd": 0.02,
                    "elapsed_sec": 2.0,
                }
            ]
        },
    )
    assert r2.status_code == 200
    assert r2.json()["ingested"] == 1

    summary = client.get("/api/telemetry/summary").json()
    assert summary["security"]["openshell_ocsf"]["denied"] == 1
    assert summary["security"]["openshell_ocsf"]["allowed"] == 1
    assert summary["agent_meter"]["total_turns"] == 1
    assert summary["agent_meter"]["avg_cache_hit_rate_pct"] == 80.0
    assert summary["agent_meter"]["total_cost_usd"] == 0.02

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    body = metrics_res.text
    assert 'geese_security_events_total{source="openshell_ocsf",outcome="denied"} 1' in body
    assert "geese_agent_turns_total 1" in body
    assert "geese_agent_cost_usd_total 0.02" in body


def test_budget_guard_triggers_auto_killswitch(client, monkeypatch):
    monkeypatch.setenv("SESSION_COST_BUDGET_USD", "0.05")
    monkeypatch.setenv("AUTO_KILLSWITCH_ON_BUDGET", "true")

    assert killswitch.is_all_blocked() is False
    res = client.post(
        "/api/telemetry/freehand",
        json={
            "turns": [
                {
                    "session_id": "s-budget",
                    "turn": 1,
                    "model": "claude-opus-4-6",
                    "input_tokens": 5000,
                    "output_tokens": 1000,
                    "cached_tokens": 0,
                    "cost_usd": 0.06,
                    "elapsed_sec": 4.2,
                }
            ]
        },
    )
    assert res.status_code == 200
    assert res.json()["auto_killswitch_triggered"] is True
    assert killswitch.is_all_blocked() is True


def test_alert_webhook_auth_and_killswitch(client, monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_TOKEN", "secret-hook-token")

    # 認証エラー
    bad = client.post("/api/alerts/webhook", json={"status": "firing", "action": "killswitch_block"})
    assert bad.status_code == 401

    # resolved は無視
    ignored = client.post(
        "/api/alerts/webhook",
        headers={"X-Alert-Token": "secret-hook-token"},
        json={"status": "resolved", "action": "killswitch_block"},
    )
    assert ignored.status_code == 200
    assert ignored.json()["status"] == "ignored"
    assert killswitch.is_all_blocked() is False

    # firing で自動遮断発動
    fired = client.post(
        "/api/alerts/webhook",
        headers={"X-Alert-Token": "secret-hook-token"},
        json={
            "status": "firing",
            "rule_name": "denied_spike",
            "severity": "critical",
            "action": "killswitch_block",
            "message": "1分間に10件以上のDENIEDを検知",
        },
    )
    assert fired.status_code == 200
    assert fired.json()["status"] == "blocked"
    assert killswitch.is_all_blocked() is True


def test_telemetry_ingest_token_protection(client, monkeypatch):
    monkeypatch.setenv("TELEMETRY_INGEST_TOKEN", "ingest-secret")
    res = client.post("/api/telemetry/ocsf", json={"events": []})
    assert res.status_code == 401
    ok = client.post(
        "/api/telemetry/ocsf",
        headers={"X-Telemetry-Token": "ingest-secret"},
        json={"events": []},
    )
    assert ok.status_code == 200
