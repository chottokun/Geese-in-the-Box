#!/usr/bin/env python3
"""ワークスペース事後監査スクリプト。

AI エージェント作業後の /workspace に対して以下を検査する:
1. 非サンプル .git/hooks の存在 (HIGH)
2. 危険な .git/config ディレクティブの存在 (HIGH)
3. テキストファイル内の生シークレット漏洩 (HIGH)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

# 危険な git config キー / 値パターン
DANGEROUS_GIT_CONFIG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("core.fsmonitor", re.compile(r"^\s*fsmonitor\s*=", re.IGNORECASE | re.MULTILINE)),
    ("core.sshCommand", re.compile(r"^\s*sshCommand\s*=", re.IGNORECASE | re.MULTILINE)),
    ("core.hooksPath", re.compile(r"^\s*hooksPath\s*=", re.IGNORECASE | re.MULTILINE)),
    ("core.pager", re.compile(r"^\s*pager\s*=", re.IGNORECASE | re.MULTILINE)),
    ("credential.helper", re.compile(r"^\s*helper\s*=", re.IGNORECASE | re.MULTILINE)),
    ("shell alias (!)", re.compile(r"^\s*[a-zA-Z0-9_.-]+\s*=\s*!", re.MULTILINE)),
    ("filter.clean/smudge", re.compile(r"^\s*(clean|smudge)\s*=", re.IGNORECASE | re.MULTILINE)),
]

# 生シークレット検出パターン
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI API Key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("Anthropic API Key", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("GitHub Token", re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("GitHub Fine-grained PAT", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("AWS Access Key ID", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Google API Key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("Private Key Header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
]

MAX_SCAN_FILE_BYTES = 1024 * 1024  # 1 MiB 超のファイルはスキップ


@dataclass(frozen=True)
class Finding:
    """監査で検知された問題項目。"""

    severity: str
    category: str
    path: str
    detail: str


def _mask_secret(value: str) -> str:
    """検知したシークレット文字列を安全にマスクする。"""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}...<REDACTED>({len(value)}chars)"


def _is_binary_bytes(sample: bytes) -> bool:
    """NUL バイトの有無で簡易的にバイナリ判定する。"""
    return b"\x00" in sample


def audit_git_hooks(root: Path) -> list[Finding]:
    """非サンプルの .git/hooks ファイルを検知する。"""
    findings: list[Finding] = []
    for dirpath, _, filenames in os.walk(root):
        p = Path(dirpath)
        if p.name == "hooks" and p.parent.name == ".git":
            for fname in sorted(filenames):
                if fname.endswith(".sample"):
                    continue
                target = p / fname
                rel = target.relative_to(root).as_posix()
                findings.append(
                    Finding(
                        severity="HIGH",
                        category="git_hook",
                        path=rel,
                        detail=f"非サンプルの Git hook が存在します: {fname}",
                    )
                )
    return findings


def audit_git_configs(root: Path) -> list[Finding]:
    """危険な .git/config 設定を検知する。"""
    findings: list[Finding] = []
    for dirpath, _, filenames in os.walk(root):
        p = Path(dirpath)
        if p.name == ".git" and "config" in filenames:
            cfg = p / "config"
            try:
                text = cfg.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = cfg.relative_to(root).as_posix()
            for label, pattern in DANGEROUS_GIT_CONFIG_PATTERNS:
                if pattern.search(text):
                    findings.append(
                        Finding(
                            severity="HIGH",
                            category="git_config",
                            path=rel,
                            detail=f"危険な Git config ディレクティブを検知: {label}",
                        )
                    )
    return findings


def audit_secrets(root: Path) -> list[Finding]:
    """テキストファイル内の生シークレット漏洩を検知する。"""
    findings: list[Finding] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # .git/objects 等はバイナリオブジェクト群のため除外
        p = Path(dirpath)
        if p.name == ".git":
            dirnames[:] = [d for d in dirnames if d not in {"objects", "logs", "refs"}]
            continue

        for fname in sorted(filenames):
            fpath = p / fname
            if fpath.is_symlink():
                continue
            try:
                size = fpath.stat().st_size
                if size == 0 or size > MAX_SCAN_FILE_BYTES:
                    continue
                raw = fpath.read_bytes()
            except OSError:
                continue

            if _is_binary_bytes(raw[:4096]):
                continue

            text = raw.decode("utf-8", errors="replace")
            rel = fpath.relative_to(root).as_posix()
            for label, pattern in SECRET_PATTERNS:
                match = pattern.search(text)
                if match:
                    findings.append(
                        Finding(
                            severity="HIGH",
                            category="secret_leak",
                            path=rel,
                            detail=f"{label} を検知: {_mask_secret(match.group(0))}",
                        )
                    )
    return findings


def run_audit(target_dir: Path) -> list[Finding]:
    """指定ディレクトリに対して全監査ルールを実行する。"""
    if not target_dir.exists():
        return []
    findings: list[Finding] = []
    findings.extend(audit_git_hooks(target_dir))
    findings.extend(audit_git_configs(target_dir))
    findings.extend(audit_secrets(target_dir))
    return findings


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント。HIGH 検知時は終了コード 1 を返す。"""
    parser = argparse.ArgumentParser(description="ワークスペース事後監査ツール")
    parser.add_argument(
        "target",
        nargs="?",
        default="workspace",
        help="監査対象ディレクトリ (デフォルト: workspace)",
    )
    parser.add_argument("--json", action="store_true", help="JSON 形式で出力")
    args = parser.parse_args(argv)

    target_dir = Path(args.target)
    findings = run_audit(target_dir)
    high_count = sum(1 for item in findings if item.severity == "HIGH")

    if args.json:
        payload = {
            "target": str(target_dir),
            "high_count": high_count,
            "findings": [asdict(item) for item in findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not findings:
            print(f"[OK] 監査完了 ({target_dir}): 問題は検出されませんでした。")
        else:
            print(f"[ALERT] 監査完了 ({target_dir}): {len(findings)} 件検出 (HIGH: {high_count})")
            for item in findings:
                print(f"  - [{item.severity}] ({item.category}) {item.path}: {item.detail}")

    return 1 if high_count > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
