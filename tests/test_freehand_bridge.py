import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_bridge():
    spec = importlib.util.spec_from_file_location(
        "freehand_otel_bridge", REPO_ROOT / "bin" / "freehand-otel-bridge.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_parse_journal_and_strip_sensitive_content(tmp_path):
    bridge = _load_bridge()
    journal = tmp_path / "journal.jsonl"
    records = [
        {"event": "session_start", "note": "no usage here"},
        {
            "session_id": "sess-001",
            "turn": 1,
            "model": "gpt-5.2",
            "provider": "openai",
            "prompt": "SECRET PROMPT BODY MUST NOT LEAK",
            "bash_output": "OPENAI_API_KEY=sk-1234567890abcdefghijklmnop",
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 250,
                "cached_tokens": 750,
                "cost_usd": 0.0125,
                "elapsed_sec": 3.4,
            },
        },
        {
            "session_id": "sk-secret-leaked-in-id-1234567890abcdef",
            "turn": 2,
            "model": "claude-opus-4-6",
            "provider": "anthropic",
            "usage": {
                "prompt_tokens": 2000,
                "completion_tokens": 500,
                "cache_read_input_tokens": 1000,
                "cost": 0.03,
                "duration_sec": 5.1,
            },
        },
    ]
    journal.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    meters = bridge.parse_journal_file(journal, sandbox_id="sb-42")
    assert len(meters) == 2

    m1 = meters[0]
    assert m1.session_id == "sess-001"
    assert m1.input_tokens == 1000
    assert m1.output_tokens == 250
    assert m1.cached_tokens == 750
    assert m1.cache_hit_rate_pct == 75.0
    assert m1.cost_usd == 0.0125
    assert m1.elapsed_sec == 3.4
    assert m1.sandbox_id == "sb-42"

    # 機密本文や生シークレットが一切含まれないことを確認
    dumped = json.dumps([m.to_safe_dict() for m in meters])
    assert "SECRET PROMPT BODY" not in dumped
    assert "sk-1234567890" not in dumped
    assert meters[1].session_id == "[REDACTED]"


def test_build_otlp_traces_payload():
    bridge = _load_bridge()
    meter = bridge.TurnMeter(
        session_id="sess-otlp",
        turn=3,
        timestamp="2026-12-06T12:00:00Z",
        model="gpt-5.2",
        provider="openai",
        input_tokens=4000,
        output_tokens=800,
        cached_tokens=3000,
        cache_hit_rate_pct=75.0,
        cost_usd=0.045,
        elapsed_sec=2.5,
        status="ok",
        sandbox_id="sb-99",
    )
    payload = bridge.build_otlp_traces_payload([meter])
    assert "resourceSpans" in payload
    spans = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 1
    assert spans[0]["name"] == "freehand.turn.3"
    attr_map = {a["key"]: a["value"] for a in spans[0]["attributes"]}
    assert attr_map["gen_ai.request.model"]["stringValue"] == "gpt-5.2"
    assert attr_map["gen_ai.usage.input_tokens"]["intValue"] == "4000"
    assert attr_map["freehand.usage.cache_hit_rate_pct"]["doubleValue"] == 75.0
    assert attr_map["openshell.sandbox.id"]["stringValue"] == "sb-99"


def test_read_new_turns_incremental_and_truncation(tmp_path):
    bridge = _load_bridge()
    journal = tmp_path / "journal.jsonl"
    rec1 = {"session_id": "s-watch", "turn": 1, "model": "gpt-5.2", "usage": {"input_tokens": 500, "output_tokens": 100, "cached_tokens": 250, "cost_usd": 0.01, "elapsed_sec": 1.2}}
    rec2 = {"session_id": "s-watch", "turn": 2, "model": "gpt-5.2", "usage": {"input_tokens": 600, "output_tokens": 150, "cached_tokens": 300, "cost_usd": 0.015, "elapsed_sec": 1.5}}

    journal.write_text(json.dumps(rec1) + "\n", encoding="utf-8")
    m1, off1, cnt1 = bridge.read_new_turns(journal, 0, 0, sandbox_id="sb-w")
    assert len(m1) == 1 and m1[0].turn == 1 and off1 > 0

    # 追記なしなら空リスト
    m_empty, off_same, cnt_same = bridge.read_new_turns(journal, off1, cnt1, sandbox_id="sb-w")
    assert m_empty == [] and off_same == off1

    # 2ターン目追記で差分のみ取得
    with journal.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec2) + "\n")
    m2, off2, cnt2 = bridge.read_new_turns(journal, off1, cnt1, sandbox_id="sb-w")
    assert len(m2) == 1 and m2[0].turn == 2 and off2 > off1

    # ローテーション/切り詰め時はオフセット0から再読込
    journal.write_text(json.dumps(rec1) + "\n", encoding="utf-8")
    m3, off3, cnt3 = bridge.read_new_turns(journal, off2, cnt2, sandbox_id="sb-w")
    assert len(m3) == 1 and m3[0].turn == 1 and off3 == off1
