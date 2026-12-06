"""
統合テレメトリ・可観測性エンドポイント:
- OpenShell OCSF セキュリティイベントの取り込み (JSONL / API)
- FreeHand ターンメーター (トークン・キャッシュ率・コスト・経過時間) の取り込み
- 実用ダッシュボード向け統合サマリ (/api/telemetry/summary)
- Prometheus メトリクス出力 (/metrics) — Grafana 連携用
- 外部監視 (Grafana Alerting / Alertmanager) からの自動キルスイッチ Webhook (/api/alerts/webhook)
"""

from __future__ import annotations

import json
import os
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app import killswitch, storage
from app.audit import LOGS_DIR, STATUS_FILE, log_control_operation, read_reverse_lines
from app.auth import get_current_user
from app.backend import get_control_backend

router = APIRouter(tags=["telemetry"])

JST = timezone(timedelta(hours=9))

OCSF_LOG_FILE = os.path.join(LOGS_DIR, "openshell-ocsf.jsonl")
FREEHAND_METER_FILE = os.path.join(LOGS_DIR, "freehand-meter.jsonl")


def _ocsf_log_path() -> str:
    return os.getenv("OPENSHELL_OCSF_LOG", OCSF_LOG_FILE)


def _freehand_meter_path() -> str:
    return os.getenv("FREEHAND_METER_LOG", FREEHAND_METER_FILE)


def _cost_budget_usd() -> float:
    raw = os.getenv("SESSION_COST_BUDGET_USD", "0").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 0.0


def _verify_ingest_token(x_telemetry_token: str | None) -> None:
    expected = os.getenv("TELEMETRY_INGEST_TOKEN", "").strip()
    if expected and not secrets.compare_digest(x_telemetry_token or "", expected):
        raise HTTPException(status_code=401, detail="invalid_telemetry_token")


def _verify_alert_token(x_alert_token: str | None) -> None:
    expected = os.getenv("ALERT_WEBHOOK_TOKEN", "").strip()
    if expected and not secrets.compare_digest(x_alert_token or "", expected):
        raise HTTPException(status_code=401, detail="invalid_alert_token")


class OcsfEventIn(BaseModel):
    time: str | None = None
    sandbox_id: str = "unknown"
    event_type: str = "NET:OPEN"
    severity: str = "MED"
    disposition: str = "DENIED"
    binary: str = ""
    destination: str = ""
    reason: str = ""


class OcsfBatchIn(BaseModel):
    events: list[OcsfEventIn] = Field(default_factory=list)


class FreeHandTurnIn(BaseModel):
    session_id: str
    turn: int = Field(ge=1)
    timestamp: str | None = None
    model: str = "unknown"
    provider: str = "unknown"
    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)
    cached_tokens: int = Field(0, ge=0)
    cache_hit_rate_pct: float = Field(0.0, ge=0.0, le=100.0)
    cost_usd: float = Field(0.0, ge=0.0)
    elapsed_sec: float = Field(0.0, ge=0.0)
    status: str = "ok"
    sandbox_id: str = ""


class FreeHandBatchIn(BaseModel):
    turns: list[FreeHandTurnIn] = Field(default_factory=list)


class AlertWebhookIn(BaseModel):
    status: str = "firing"
    rule_name: str = "external_alert"
    severity: str = "critical"
    action: str = "killswitch_block"
    message: str = ""


def _append_jsonl(path: str, records: list[dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _load_ocsf_events(max_lines: int = 500) -> list[dict[str, Any]]:
    path = _ocsf_log_path()
    if not os.path.exists(path):
        return []
    events: list[dict[str, Any]] = []
    for line in read_reverse_lines(path, max_scan_lines=max_lines):
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def _load_freehand_turns(max_lines: int = 500) -> list[dict[str, Any]]:
    path = _freehand_meter_path()
    if not os.path.exists(path):
        return []
    turns: list[dict[str, Any]] = []
    for line in read_reverse_lines(path, max_scan_lines=max_lines):
        try:
            turns.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return turns


def _load_squid_summary() -> dict[str, Any]:
    if os.path.exists(STATUS_FILE):
        try:
            with open(STATUS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("summary", {})
        except Exception:
            pass
    return {"total_requests": 0, "allowed": 0, "denied": 0, "block_rate_pct": 0}


def build_telemetry_summary() -> dict[str, Any]:
    backend = get_control_backend()
    squid_sum = _load_squid_summary()
    ocsf_events = _load_ocsf_events()
    turns = _load_freehand_turns()

    ocsf_denied = [e for e in ocsf_events if str(e.get("disposition", "")).upper() == "DENIED"]
    ocsf_allowed = [e for e in ocsf_events if str(e.get("disposition", "")).upper() != "DENIED"]

    denied_dest_counter = Counter(e.get("destination", "unknown") for e in ocsf_denied if e.get("destination"))
    denied_bin_counter = Counter(e.get("binary", "unknown") for e in ocsf_denied if e.get("binary"))

    total_in = sum(int(t.get("input_tokens", 0)) for t in turns)
    total_out = sum(int(t.get("output_tokens", 0)) for t in turns)
    total_cached = sum(int(t.get("cached_tokens", 0)) for t in turns)
    total_cost = round(sum(float(t.get("cost_usd", 0.0)) for t in turns), 6)
    avg_elapsed = round(sum(float(t.get("elapsed_sec", 0.0)) for t in turns) / len(turns), 3) if turns else 0.0
    avg_cache_pct = round((min(total_cached, total_in) / total_in) * 100.0, 2) if total_in > 0 else 0.0

    sessions = sorted({str(t.get("session_id", "")) for t in turns if t.get("session_id")})
    budget = _cost_budget_usd()
    budget_used_pct = round((total_cost / budget) * 100.0, 2) if budget > 0 else 0.0

    return {
        "timestamp": datetime.now(JST).isoformat(),
        "backend": backend.info(),
        "killswitch_blocked": killswitch.is_all_blocked(),
        "security": {
            "squid": {
                "total": int(squid_sum.get("total_requests", 0)),
                "allowed": int(squid_sum.get("allowed", 0)),
                "denied": int(squid_sum.get("denied", 0)),
            },
            "openshell_ocsf": {
                "total": len(ocsf_events),
                "allowed": len(ocsf_allowed),
                "denied": len(ocsf_denied),
                "top_denied_destinations": [
                    {"destination": dest, "count": cnt} for dest, cnt in denied_dest_counter.most_common(10)
                ],
                "top_denied_binaries": [
                    {"binary": b, "count": cnt} for b, cnt in denied_bin_counter.most_common(10)
                ],
                "recent_denied": ocsf_denied[:20],
            },
        },
        "agent_meter": {
            "sessions_count": len(sessions),
            "total_turns": len(turns),
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_cached_tokens": total_cached,
            "avg_cache_hit_rate_pct": avg_cache_pct,
            "total_cost_usd": total_cost,
            "avg_elapsed_sec": avg_elapsed,
            "budget_usd": budget,
            "budget_used_pct": budget_used_pct,
            "budget_exceeded": bool(budget > 0 and total_cost >= budget),
            "recent_turns": turns[:20],
        },
    }


@router.post("/api/telemetry/ocsf")
def ingest_ocsf(
    body: OcsfBatchIn,
    x_telemetry_token: str | None = Header(default=None),
):
    _verify_ingest_token(x_telemetry_token)
    now_iso = datetime.now(JST).isoformat()
    records = []
    for ev in body.events:
        rec = ev.model_dump()
        if not rec["time"]:
            rec["time"] = now_iso
        records.append(rec)
    if records:
        _append_jsonl(_ocsf_log_path(), records)
    return {"status": "ok", "ingested": len(records)}


@router.post("/api/telemetry/freehand")
def ingest_freehand(
    body: FreeHandBatchIn,
    x_telemetry_token: str | None = Header(default=None),
):
    _verify_ingest_token(x_telemetry_token)
    now_iso = datetime.now(JST).isoformat()
    records = []
    for turn in body.turns:
        rec = turn.model_dump()
        if not rec["timestamp"]:
            rec["timestamp"] = now_iso
        if rec["input_tokens"] > 0 and rec["cache_hit_rate_pct"] == 0.0 and rec["cached_tokens"] > 0:
            rec["cache_hit_rate_pct"] = round(
                (min(rec["cached_tokens"], rec["input_tokens"]) / rec["input_tokens"]) * 100.0, 2
            )
        records.append(rec)

    if records:
        _append_jsonl(_freehand_meter_path(), records)

    # オプション: 予算超過時の自動キルスイッチ (AUTO_KILLSWITCH_ON_BUDGET=true)
    auto_triggered = False
    budget = _cost_budget_usd()
    if budget > 0 and os.getenv("AUTO_KILLSWITCH_ON_BUDGET", "false").lower() in ("1", "true"):
        summary = build_telemetry_summary()
        if summary["agent_meter"]["budget_exceeded"] and not killswitch.is_all_blocked():
            storage.create_killswitch_backup(killswitch.WHITELIST_FILE, killswitch.BACKUP_FILE)
            storage.apply_block_all(killswitch.WHITELIST_FILE)
            res = get_control_backend().apply_block_all()
            log_control_operation(
                action="killswitch_budget_auto_block",
                details=f"予算超過 (${summary['agent_meter']['total_cost_usd']:.4f} >= ${budget:.4f}) により自動遮断: {res.message}",
                client_ip="telemetry-budget-guard",
                previous_state="online",
                new_state="blocked",
            )
            auto_triggered = True

    return {"status": "ok", "ingested": len(records), "auto_killswitch_triggered": auto_triggered}


@router.get("/api/telemetry/summary", dependencies=[Depends(get_current_user)])
def get_telemetry_summary():
    return build_telemetry_summary()


@router.post("/api/alerts/webhook")
def receive_alert_webhook(
    body: AlertWebhookIn,
    request: Request,
    x_alert_token: str | None = Header(default=None),
):
    """Grafana Alerting / Alertmanager 等からの通知を受け、条件一致時に自動キルスイッチを発動する。"""
    _verify_alert_token(x_alert_token)
    client_ip = request.client.host if request.client else "webhook"

    if body.status.lower() != "firing" or body.action != "killswitch_block":
        return {"status": "ignored", "reason": f"status={body.status}, action={body.action}"}

    already_blocked = killswitch.is_all_blocked()
    storage.create_killswitch_backup(killswitch.WHITELIST_FILE, killswitch.BACKUP_FILE)
    storage.apply_block_all(killswitch.WHITELIST_FILE)
    res = get_control_backend().apply_block_all()

    log_control_operation(
        action="killswitch_webhook_block",
        details=f"外部アラート '{body.rule_name}' ({body.severity}) により自動遮断: {body.message} / {res.message}",
        client_ip=client_ip,
        previous_state="blocked" if already_blocked else "online",
        new_state="blocked",
    )

    return {
        "status": "blocked",
        "rule_name": body.rule_name,
        "backend": res.backend,
        "backend_ok": res.ok,
    }


@router.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics():
    """Grafana / Prometheus 向けの標準メトリクスエンドポイント。"""
    summary = build_telemetry_summary()
    squid = summary["security"]["squid"]
    ocsf = summary["security"]["openshell_ocsf"]
    meter = summary["agent_meter"]
    ks_val = 1 if summary["killswitch_blocked"] else 0

    lines = [
        "# HELP geese_killswitch_active Emergency killswitch state (1=blocked, 0=online).",
        "# TYPE geese_killswitch_active gauge",
        f"geese_killswitch_active {ks_val}",
        "# HELP geese_security_events_total Network/security policy events by source and outcome.",
        "# TYPE geese_security_events_total counter",
        f'geese_security_events_total{{source="squid",outcome="allowed"}} {squid["allowed"]}',
        f'geese_security_events_total{{source="squid",outcome="denied"}} {squid["denied"]}',
        f'geese_security_events_total{{source="openshell_ocsf",outcome="allowed"}} {ocsf["allowed"]}',
        f'geese_security_events_total{{source="openshell_ocsf",outcome="denied"}} {ocsf["denied"]}',
        "# HELP geese_agent_turns_total Total recorded agent turns.",
        "# TYPE geese_agent_turns_total counter",
        f'geese_agent_turns_total {meter["total_turns"]}',
        "# HELP geese_agent_tokens_total Total agent tokens by type.",
        "# TYPE geese_agent_tokens_total counter",
        f'geese_agent_tokens_total{{type="input"}} {meter["total_input_tokens"]}',
        f'geese_agent_tokens_total{{type="output"}} {meter["total_output_tokens"]}',
        f'geese_agent_tokens_total{{type="cached"}} {meter["total_cached_tokens"]}',
        "# HELP geese_agent_cost_usd_total Cumulative agent inference cost in USD.",
        "# TYPE geese_agent_cost_usd_total counter",
        f'geese_agent_cost_usd_total {meter["total_cost_usd"]}',
        "# HELP geese_agent_cache_hit_ratio Average prompt cache hit ratio (0-1).",
        "# TYPE geese_agent_cache_hit_ratio gauge",
        f'geese_agent_cache_hit_ratio {round(meter["avg_cache_hit_rate_pct"] / 100.0, 4)}',
    ]
    return "\n".join(lines) + "\n"
