"""FreeHand model_call 専用メータリング・予算／トークン上限ガード・Prometheus メトリクス。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Cookie, Depends, Request
from fastapi.responses import PlainTextResponse

from app import storage
from app.audit import log_control_operation
from app.auth import get_current_user
from app.backend import OpenShellBackend

router = APIRouter(tags=["telemetry"])

logger = logging.getLogger("control-panel")
_DEFAULT_DATA_DIR = str(Path(__file__).resolve().parents[2] / "data")

# 許可する model_call トップレベルキーのみ（本文・コマンド出力は構造上除外）
_MODEL_CALL_EVENTS: list[dict[str, Any]] = []
_SEEN_EVENT_KEYS: set[tuple[Any, ...]] = set()
_BUDGET_KILLSWITCH_TRIGGERED: bool = False


def reset_telemetry_store() -> None:
    """テスト用にテレメトリ保持状態をリセットする。"""
    global _BUDGET_KILLSWITCH_TRIGGERED
    _MODEL_CALL_EVENTS.clear()
    _SEEN_EVENT_KEYS.clear()
    _BUDGET_KILLSWITCH_TRIGGERED = False


def _to_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _to_float(val: Any) -> float:
    try:
        return float(val) if val is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def extract_model_call(record: dict[str, Any]) -> dict[str, Any] | None:
    """kind == 'model_call' のメータリング数値項目のみを抽出し、他の kind は無視する。"""
    if not isinstance(record, dict) or record.get("kind") != "model_call":
        return None

    return {
        "ts": _to_float(record.get("ts")),
        "turn": _to_int(record.get("turn")),
        "model": str(record.get("model") or "unknown"),
        "input_tokens": _to_int(record.get("input_tokens")),
        "cached_tokens": _to_int(record.get("cached_tokens")),
        "cache_write_tokens": _to_int(record.get("cache_write_tokens")),
        "output_tokens": _to_int(record.get("output_tokens")),
        "reasoning_tokens": _to_int(record.get("reasoning_tokens")),
        "cost_usd": _to_float(record.get("cost_usd")),
        "latency_s": _to_float(record.get("latency_s")),
    }


def _event_dedup_key(record: dict[str, Any], extracted: dict[str, Any]) -> tuple[Any, ...]:
    return (
        extracted["ts"],
        extracted["turn"],
        record.get("request"),
        extracted["model"],
        extracted["input_tokens"],
        extracted["output_tokens"],
    )


def _record_event(record: dict[str, Any]) -> bool:
    extracted = extract_model_call(record)
    if extracted is None:
        return False
    dedup_key = _event_dedup_key(record, extracted)
    if dedup_key in _SEEN_EVENT_KEYS:
        return False
    _SEEN_EVENT_KEYS.add(dedup_key)
    _MODEL_CALL_EVENTS.append(extracted)
    return True


def _sync_from_journal_env() -> None:
    """FREEHAND_JOURNAL_PATH が設定されていれば journal.jsonl から model_call を同期する。"""
    raw_path = os.getenv("FREEHAND_JOURNAL_PATH", "").strip()
    if not raw_path:
        return
    target = Path(raw_path)
    if not target.exists():
        return

    files = [target] if target.is_file() else sorted(target.rglob("journal.jsonl"))
    for fp in files:
        try:
            for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if isinstance(rec, dict):
                    _record_event(rec)
        except Exception:
            continue


def _get_budget_config() -> tuple[float, int, bool]:
    cost_budget = _to_float(os.getenv("SESSION_COST_BUDGET_USD", "0"))
    token_budget = _to_int(os.getenv("SESSION_TOKEN_BUDGET", "0"))
    auto_ks = os.getenv("AUTO_KILLSWITCH_ON_BUDGET", "false").strip().lower() in ("true", "1", "yes")
    return cost_budget, token_budget, auto_ks


def _trigger_auto_killswitch(reason: str) -> None:
    data_dir = os.getenv("DATA_DIR", _DEFAULT_DATA_DIR)
    whitelist_file = os.path.join(data_dir, "whitelist.txt")
    backup_file = os.path.join(data_dir, ".whitelist.txt.bak")

    storage.create_killswitch_backup(whitelist_file, backup_file)
    storage.apply_block_all(whitelist_file)

    _ok, msg = OpenShellBackend().block_all()

    log_control_operation(
        action="budget_killswitch_triggered",
        details=f"予算/トークン上限超過により自動キルスイッチ発動 ({reason}): {msg}",
        client_ip="system",
        previous_state="online",
        new_state="blocked",
    )


def compute_summary() -> dict[str, Any]:
    """現在の model_call 集計および予算超過判定を返す。"""
    global _BUDGET_KILLSWITCH_TRIGGERED
    _sync_from_journal_env()

    total_calls = len(_MODEL_CALL_EVENTS)
    total_input = sum(e["input_tokens"] for e in _MODEL_CALL_EVENTS)
    total_cached = sum(e["cached_tokens"] for e in _MODEL_CALL_EVENTS)
    total_cache_write = sum(e["cache_write_tokens"] for e in _MODEL_CALL_EVENTS)
    total_output = sum(e["output_tokens"] for e in _MODEL_CALL_EVENTS)
    total_reasoning = sum(e["reasoning_tokens"] for e in _MODEL_CALL_EVENTS)
    total_tokens = total_input + total_output
    total_cost = round(sum(e["cost_usd"] for e in _MODEL_CALL_EVENTS), 6)
    total_latency = round(sum(e["latency_s"] for e in _MODEL_CALL_EVENTS), 4)
    avg_latency = round(total_latency / total_calls, 4) if total_calls > 0 else 0.0

    cost_budget, token_budget, auto_ks = _get_budget_config()
    cost_exceeded = cost_budget > 0 and total_cost > cost_budget
    token_exceeded = token_budget > 0 and total_tokens > token_budget
    budget_exceeded = cost_exceeded or token_exceeded

    if budget_exceeded and auto_ks and not _BUDGET_KILLSWITCH_TRIGGERED:
        _BUDGET_KILLSWITCH_TRIGGERED = True
        reasons = []
        if cost_exceeded:
            reasons.append(f"cost={total_cost}>{cost_budget}")
        if token_exceeded:
            reasons.append(f"tokens={total_tokens}>{token_budget}")
        _trigger_auto_killswitch(", ".join(reasons))

    return {
        "total_calls": total_calls,
        "input_tokens": total_input,
        "cached_tokens": total_cached,
        "cache_write_tokens": total_cache_write,
        "output_tokens": total_output,
        "reasoning_tokens": total_reasoning,
        "total_tokens": total_tokens,
        "total_cost_usd": total_cost,
        "total_latency_s": total_latency,
        "avg_latency_s": avg_latency,
        "cost_budget_usd": cost_budget,
        "token_budget": token_budget,
        "budget_exceeded": budget_exceeded,
        "auto_killswitch_triggered": _BUDGET_KILLSWITCH_TRIGGERED,
        "recent_calls": list(reversed(_MODEL_CALL_EVENTS[-20:])),
    }


@router.post("/api/telemetry/freehand", dependencies=[Depends(get_current_user)])
def ingest_freehand_telemetry(payload: dict[str, Any] = Body(...)):
    """FreeHand model_call イベントを受信・記録する。"""
    records = payload.get("records") if isinstance(payload.get("records"), list) else [payload]
    ingested = 0
    ignored = 0
    for rec in records:
        if isinstance(rec, dict) and _record_event(rec):
            ingested += 1
        else:
            ignored += 1

    summary = compute_summary()
    return {
        "status": "ok",
        "ingested": ingested,
        "ignored": ignored,
        "summary": summary,
    }


@router.get("/api/telemetry/summary", dependencies=[Depends(get_current_user)])
def get_telemetry_summary():
    """FreeHand model_call 集計サマリーを返す。"""
    return compute_summary()


@router.get("/metrics")
def get_prometheus_metrics(request: Request, cp_session: str | None = Cookie(None)):
    """Prometheus 形式で FreeHand メータリングメトリクスを返す。"""
    require_auth = os.getenv("METRICS_REQUIRE_AUTH", "false").strip().lower() in ("true", "1", "yes")
    if require_auth:
        get_current_user(request, cp_session)

    s = compute_summary()
    lines = [
        "# HELP freehand_model_calls_total Total number of FreeHand model_call events",
        "# TYPE freehand_model_calls_total counter",
        f"freehand_model_calls_total {s['total_calls']}",
        "# HELP freehand_input_tokens_total Total input tokens",
        "# TYPE freehand_input_tokens_total counter",
        f"freehand_input_tokens_total {s['input_tokens']}",
        "# HELP freehand_cached_tokens_total Total cached tokens",
        "# TYPE freehand_cached_tokens_total counter",
        f"freehand_cached_tokens_total {s['cached_tokens']}",
        "# HELP freehand_output_tokens_total Total output tokens",
        "# TYPE freehand_output_tokens_total counter",
        f"freehand_output_tokens_total {s['output_tokens']}",
        "# HELP freehand_reasoning_tokens_total Total reasoning tokens",
        "# TYPE freehand_reasoning_tokens_total counter",
        f"freehand_reasoning_tokens_total {s['reasoning_tokens']}",
        "# HELP freehand_cost_usd_total Total cost in USD",
        "# TYPE freehand_cost_usd_total counter",
        f"freehand_cost_usd_total {s['total_cost_usd']}",
        "# HELP freehand_latency_seconds_sum Sum of model_call latency in seconds",
        "# TYPE freehand_latency_seconds_sum counter",
        f"freehand_latency_seconds_sum {s['total_latency_s']}",
        "# HELP freehand_budget_exceeded Whether session budget or token limit is exceeded (1=exceeded, 0=ok)",
        "# TYPE freehand_budget_exceeded gauge",
        f"freehand_budget_exceeded {1 if s['budget_exceeded'] else 0}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")


async def telemetry_budget_watcher_loop(interval_seconds: float | None = None) -> None:
    """FREEHAND_JOURNAL_PATH 設定時にバックグラウンドで予算／トークン上限を定期評価する。"""
    if interval_seconds is None:
        raw_interval = os.getenv("TELEMETRY_WATCH_INTERVAL_SECONDS", "5.0")
        try:
            interval = max(0.1, float(raw_interval))
        except ValueError:
            interval = 5.0
    else:
        interval = max(0.05, float(interval_seconds))

    while True:
        try:
            if os.getenv("FREEHAND_JOURNAL_PATH", "").strip():
                compute_summary()
        except Exception as exc:
            logger.warning("テレメトリ予算監視ループでエラーが発生しました: %s", exc)
        await asyncio.sleep(interval)
