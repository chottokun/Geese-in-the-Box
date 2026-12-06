#!/usr/bin/env python3
"""
FreeHand ローカルセッションログ (journal.jsonl / transcript.json) から
ターンごとのトークン・キャッシュ率・コスト・経過時間を抽出し、
機密情報 (プロンプト本文・コマンド出力・APIキー等) を除外したうえで
OTLP/HTTP (OpenShell Agent Trace Relay / OTel Collector) または
Geese-in-the-Box Control Panel へ送信する軽量ブリッジ。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 送信を許可する属性のみを明示的に定義 (プロンプト・ツール出力・環境変数は一切送信しない)
ALLOWED_STRING_FIELDS = {"session_id", "model", "provider", "status", "sandbox_id"}


@dataclass
class TurnMeter:
    session_id: str
    turn: int
    timestamp: str
    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cache_hit_rate_pct: float
    cost_usd: float
    elapsed_sec: float
    status: str = "ok"
    sandbox_id: str = ""

    def to_safe_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_int(val: Any) -> int:
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return 0


def _safe_float(val: Any) -> float:
    try:
        return max(0.0, float(val))
    except (TypeError, ValueError):
        return 0.0


def _sanitize_label(val: Any, max_len: int = 128) -> str:
    """ラベル文字列から制御文字やシークレットらしき長大文字列を除去する。"""
    s = str(val or "").replace("\n", " ").replace("\r", " ").strip()
    if any(prefix in s for prefix in ("sk-", "sk-ant-", "ghp_", "AIza", "Bearer ")):
        return "[REDACTED]"
    return s[:max_len]


def compute_cache_hit_rate(input_tokens: int, cached_tokens: int) -> float:
    if input_tokens <= 0:
        return 0.0
    rate = (min(cached_tokens, input_tokens) / input_tokens) * 100.0
    return round(rate, 2)


def extract_turn_meter(
    record: dict[str, Any],
    *,
    default_session_id: str,
    default_turn: int,
    sandbox_id: str = "",
) -> TurnMeter | None:
    """
    FreeHand の journal.jsonl / trace レコード 1 件から安全な TurnMeter を抽出する。
    usage / meter / tokens のいずれも含まない非ターン行は None を返す。
    """
    if not isinstance(record, dict):
        return None

    usage = record.get("usage") or record.get("meter") or record.get("tokens") or {}
    if not isinstance(usage, dict):
        usage = {}

    # トップレベルまたは usage ネストからメトリクスを取得
    in_tok = _safe_int(
        usage.get("input_tokens", usage.get("prompt_tokens", record.get("input_tokens", 0)))
    )
    out_tok = _safe_int(
        usage.get("output_tokens", usage.get("completion_tokens", record.get("output_tokens", 0)))
    )
    cached_tok = _safe_int(
        usage.get(
            "cached_tokens",
            usage.get(
                "cache_read_input_tokens",
                usage.get("cached_input_tokens", record.get("cached_tokens", 0)),
            ),
        )
    )
    cost = _safe_float(usage.get("cost_usd", usage.get("cost", record.get("cost_usd", 0.0))))
    elapsed = _safe_float(
        usage.get("elapsed_sec", usage.get("duration_sec", record.get("elapsed_sec", 0.0)))
    )

    if in_tok == 0 and out_tok == 0 and cost == 0.0 and elapsed == 0.0:
        return None

    ts = str(record.get("timestamp") or datetime.now(timezone.utc).isoformat())
    turn = _safe_int(record.get("turn", default_turn)) or default_turn
    session_id = _sanitize_label(record.get("session_id") or default_session_id, 64)
    model = _sanitize_label(record.get("model") or usage.get("model") or "unknown", 64)
    provider = _sanitize_label(record.get("provider") or "unknown", 32)
    status = _sanitize_label(record.get("status") or "ok", 32)

    return TurnMeter(
        session_id=session_id,
        turn=turn,
        timestamp=ts,
        model=model,
        provider=provider,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cached_tokens=cached_tok,
        cache_hit_rate_pct=compute_cache_hit_rate(in_tok, cached_tok),
        cost_usd=round(cost, 6),
        elapsed_sec=round(elapsed, 3),
        status=status,
        sandbox_id=_sanitize_label(sandbox_id or os.getenv("OPENSHELL_SANDBOX_ID", ""), 64),
    )


def parse_journal_file(path: Path, sandbox_id: str = "") -> list[TurnMeter]:
    """FreeHand の journal.jsonl を読み込み、TurnMeter リストを返す。"""
    if not path.exists():
        return []

    default_session_id = path.parent.parent.name if path.parent.name == "log" else path.stem
    meters: list[TurnMeter] = []
    turn_idx = 0

    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            turn_idx += 1
            meter = extract_turn_meter(
                rec,
                default_session_id=default_session_id,
                default_turn=turn_idx,
                sandbox_id=sandbox_id,
            )
            if meter is not None:
                meters.append(meter)
    return meters


def build_otlp_traces_payload(meters: list[TurnMeter], service_name: str = "freehand-agent") -> dict[str, Any]:
    """
    TurnMeter リストを標準 OTLP/HTTP JSON (ExportTraceServiceRequest) 形式へ変換する。
    OpenShell Agent Trace Relay (OTEL_EXPORTER_OTLP_ENDPOINT) へそのまま送信可能。
    """
    spans: list[dict[str, Any]] = []
    now_ns = time.time_ns()

    for m in meters:
        trace_id = hashlib.sha256(f"{m.session_id}".encode("utf-8")).hexdigest()[:32]
        span_id = hashlib.sha256(f"{m.session_id}:{m.turn}:{m.timestamp}".encode("utf-8")).hexdigest()[:16]
        duration_ns = int(m.elapsed_sec * 1_000_000_000)
        end_ns = now_ns
        start_ns = max(0, end_ns - duration_ns)

        attributes = [
            {"key": "gen_ai.system", "value": {"stringValue": m.provider}},
            {"key": "gen_ai.request.model", "value": {"stringValue": m.model}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": str(m.input_tokens)}},
            {"key": "gen_ai.usage.output_tokens", "value": {"intValue": str(m.output_tokens)}},
            {"key": "freehand.usage.cached_tokens", "value": {"intValue": str(m.cached_tokens)}},
            {"key": "freehand.usage.cache_hit_rate_pct", "value": {"doubleValue": m.cache_hit_rate_pct}},
            {"key": "freehand.usage.cost_usd", "value": {"doubleValue": m.cost_usd}},
            {"key": "freehand.session.id", "value": {"stringValue": m.session_id}},
            {"key": "freehand.turn.number", "value": {"intValue": str(m.turn)}},
            {"key": "freehand.turn.status", "value": {"stringValue": m.status}},
        ]
        if m.sandbox_id:
            attributes.append({"key": "openshell.sandbox.id", "value": {"stringValue": m.sandbox_id}})

        spans.append(
            {
                "traceId": trace_id,
                "spanId": span_id,
                "name": f"freehand.turn.{m.turn}",
                "kind": 1,
                "startTimeUnixNano": str(start_ns),
                "endTimeUnixNano": str(end_ns),
                "attributes": attributes,
            }
        )

    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": service_name}},
                        {"key": "telemetry.sdk.name", "value": {"stringValue": "geese-freehand-bridge"}},
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "geese.freehand.meter", "version": "1.0.0"},
                        "spans": spans,
                    }
                ],
            }
        ]
    }


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float = 5.0) -> int:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status)



def read_new_turns(
    path: Path,
    offset: int,
    turn_counter: int,
    sandbox_id: str = "",
) -> tuple[list[TurnMeter], int, int]:
    """
    指定バイトオフセット以降に追記された行のみを読み取り、TurnMeter と更新後のオフセットを返す。
    ファイルがローテーション／切り詰められた場合はオフセットを 0 にリセットする。
    """
    if not path.exists():
        return [], 0, 0

    file_size = path.stat().st_size
    if file_size < offset:
        offset = 0
        turn_counter = 0

    if file_size == offset:
        return [], offset, turn_counter

    default_session_id = path.parent.parent.name if path.parent.name == "log" else path.stem
    meters: list[TurnMeter] = []

    with path.open("rb") as f:
        f.seek(offset)
        raw = f.read()
        new_offset = f.tell()

    for b_line in raw.splitlines():
        line = b_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        turn_counter += 1
        meter = extract_turn_meter(
            rec,
            default_session_id=default_session_id,
            default_turn=turn_counter,
            sandbox_id=sandbox_id,
        )
        if meter is not None:
            meters.append(meter)

    return meters, new_offset, turn_counter


def dispatch_meters(
    meters: list[TurnMeter],
    *,
    otlp_endpoint: str = "",
    control_panel_url: str = "",
    dry_run: bool = False,
) -> int:
    if not meters:
        return 0
    if dry_run:
        print(json.dumps([m.to_safe_dict() for m in meters], ensure_ascii=False, indent=2))
        return 0

    rc = 0
    if otlp_endpoint:
        otlp_url = otlp_endpoint.rstrip("/") + "/v1/traces"
        payload = build_otlp_traces_payload(meters)
        try:
            status = post_json(otlp_url, payload)
            print(f"[OTLP] {len(meters)} 件を {otlp_url} へ送信しました (HTTP {status})")
        except urllib.error.URLError as exc:
            print(f"[OTLP] 送信失敗 ({otlp_url}): {exc}", file=sys.stderr)
            rc = 1

    if control_panel_url:
        cp_url = control_panel_url.rstrip("/") + "/api/telemetry/freehand"
        headers = {}
        token = os.getenv("TELEMETRY_INGEST_TOKEN", "")
        if token:
            headers["X-Telemetry-Token"] = token
        try:
            status = post_json(cp_url, {"turns": [m.to_safe_dict() for m in meters]}, headers=headers)
            print(f"[ControlPanel] {len(meters)} 件を {cp_url} へ送信しました (HTTP {status})")
        except urllib.error.URLError as exc:
            print(f"[ControlPanel] 送信失敗 ({cp_url}): {exc}", file=sys.stderr)
            rc = 1
    return rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FreeHand ログを OTLP / Control Panel へ安全に転送します。")
    parser.add_argument("--journal", required=True, help="FreeHand の journal.jsonl パス")
    parser.add_argument(
        "--otlp-endpoint",
        default=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
        help="OTLP/HTTP エンドポイント (例: http://127.0.0.1:4318)",
    )
    parser.add_argument(
        "--control-panel-url",
        default=os.getenv("CONTROL_PANEL_URL", ""),
        help="Control Panel ベース URL (例: http://control-panel:8000)",
    )
    parser.add_argument("--sandbox-id", default=os.getenv("OPENSHELL_SANDBOX_ID", ""), help="OpenShell サンドボックス ID")
    parser.add_argument("--dry-run", action="store_true", help="送信せず抽出結果の JSON を標準出力へ出す")
    parser.add_argument("--watch", action="store_true", help="journal.jsonl の追記を監視してリアルタイム送信する")
    parser.add_argument("--interval", type=float, default=2.0, help="--watch 時のポーリング間隔 (秒)")
    args = parser.parse_args(argv)

    if args.watch:
        offset = 0
        turn_counter = 0
        journal_path = Path(args.journal)
        try:
            while True:
                new_meters, offset, turn_counter = read_new_turns(
                    journal_path, offset, turn_counter, sandbox_id=args.sandbox_id
                )
                if new_meters:
                    dispatch_meters(
                        new_meters,
                        otlp_endpoint=args.otlp_endpoint,
                        control_panel_url=args.control_panel_url,
                        dry_run=args.dry_run,
                    )
                time.sleep(max(0.2, args.interval))
        except KeyboardInterrupt:
            return 0

    meters = parse_journal_file(Path(args.journal), sandbox_id=args.sandbox_id)
    if not meters:
        print("抽出対象のターンメトリクスがありませんでした。")
        return 0

    if args.dry_run:
        print(json.dumps([m.to_safe_dict() for m in meters], ensure_ascii=False, indent=2))
        return 0

    if args.otlp_endpoint:
        otlp_url = args.otlp_endpoint.rstrip("/") + "/v1/traces"
        payload = build_otlp_traces_payload(meters)
        try:
            status = post_json(otlp_url, payload)
            print(f"[OTLP] {len(meters)} 件を {otlp_url} へ送信しました (HTTP {status})")
        except urllib.error.URLError as exc:
            print(f"[OTLP] 送信失敗 ({otlp_url}): {exc}", file=sys.stderr)
            return 1

    if args.control_panel_url:
        cp_url = args.control_panel_url.rstrip("/") + "/api/telemetry/freehand"
        headers = {}
        token = os.getenv("TELEMETRY_INGEST_TOKEN", "")
        if token:
            headers["X-Telemetry-Token"] = token
        try:
            status = post_json(cp_url, {"turns": [m.to_safe_dict() for m in meters]}, headers=headers)
            print(f"[ControlPanel] {len(meters)} 件を {cp_url} へ送信しました (HTTP {status})")
        except urllib.error.URLError as exc:
            print(f"[ControlPanel] 送信失敗 ({cp_url}): {exc}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
