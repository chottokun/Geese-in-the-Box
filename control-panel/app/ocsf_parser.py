"""OpenShell 0.1.11 のテキスト形式 OCSF ログパーサ。"""

from __future__ import annotations

import re
from typing import Iterable

# 例: [1796599094.939] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED /usr/bin/curl(69) -> example.com:443 [reason:transparent_tcp_policy_denied]
_NET_OPEN_RE = re.compile(
    r"^\[(?P<timestamp>[^\]]+)\]\s+\[(?P<source>[^\]]+)\]\s+\[OCSF\s*\]\s+\[ocsf\]\s+"
    r"(?P<event_type>NET:OPEN)\s+\[(?P<severity>[^\]]+)\]\s+"
    r"(?P<action>DENIED|ALLOWED)\s+(?P<binary>[^(\s]+)(?:\((?P<pid>\d+)\))?\s+->\s+"
    r"(?P<domain>[^:\s]+):(?P<port>\d+)(?:\s+\[reason:(?P<reason>[^\]]+)\])?"
)

# 例: [1796599094.937] [sandbox] [OCSF ] [ocsf] NET:REFUSE [MED] DENIED example.com [reason:policy_dns_ineligible]
_NET_REFUSE_RE = re.compile(
    r"^\[(?P<timestamp>[^\]]+)\]\s+\[(?P<source>[^\]]+)\]\s+\[OCSF\s*\]\s+\[ocsf\]\s+"
    r"(?P<event_type>NET:REFUSE)\s+\[(?P<severity>[^\]]+)\]\s+"
    r"(?P<action>DENIED|ALLOWED)\s+(?P<domain>[^\s\[]+)(?:\s+\[reason:(?P<reason>[^\]]+)\])?"
)


def parse_ocsf_line(line: str) -> dict[str, str | int | None] | None:
    """OpenShell OCSF テキストログ 1 行を構造化辞書へ変換する。非対象行は None を返す。"""
    stripped = line.strip()
    if not stripped:
        return None

    m_open = _NET_OPEN_RE.match(stripped)
    if m_open:
        return {
            "timestamp": m_open.group("timestamp"),
            "source": m_open.group("source"),
            "event_type": m_open.group("event_type"),
            "severity": m_open.group("severity"),
            "action": m_open.group("action"),
            "binary": m_open.group("binary"),
            "pid": int(m_open.group("pid")) if m_open.group("pid") else None,
            "domain": m_open.group("domain"),
            "port": int(m_open.group("port")),
            "reason": m_open.group("reason"),
            "raw": stripped,
        }

    m_refuse = _NET_REFUSE_RE.match(stripped)
    if m_refuse:
        return {
            "timestamp": m_refuse.group("timestamp"),
            "source": m_refuse.group("source"),
            "event_type": m_refuse.group("event_type"),
            "severity": m_refuse.group("severity"),
            "action": m_refuse.group("action"),
            "binary": None,
            "pid": None,
            "domain": m_refuse.group("domain"),
            "port": None,
            "reason": m_refuse.group("reason"),
            "raw": stripped,
        }

    return None


def parse_ocsf_lines(lines: Iterable[str], only_denied: bool = True) -> list[dict[str, str | int | None]]:
    """複数行の OpenShell ログから OCSF イベント一覧を抽出する。"""
    results: list[dict[str, str | int | None]] = []
    for line in lines:
        parsed = parse_ocsf_line(line)
        if not parsed:
            continue
        if only_denied and parsed.get("action") != "DENIED":
            continue
        results.append(parsed)
    return results
