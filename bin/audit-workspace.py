#!/usr/bin/env python3
"""
ワークスペース事後監査ツール (Post-Session Workspace Security Audit)。
OpenShell / Docker 隔離でも防げない「共有 /workspace 経由の攻撃」をセッション後に機械検査する:
1. .git/hooks 配下の非サンプル・実行可能フックの追加/改ざん検知
2. .git/config 内の危険なコマンド実行ディレクティブ (core.hooksPath, core.fsmonitor, core.sshCommand, shell alias) 検知
3. ワークスペース内ファイルへの生 API キー / 秘密鍵の誤出力検知
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("anthropic_key", re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("github_pat", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
]

DANGEROUS_GIT_CONFIG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("core.hooksPath", re.compile(r"^\s*hooksPath\s*=", re.IGNORECASE)),
    ("core.fsmonitor", re.compile(r"^\s*fsmonitor\s*=", re.IGNORECASE)),
    ("core.sshCommand", re.compile(r"^\s*sshCommand\s*=", re.IGNORECASE)),
    ("core.pager_exec", re.compile(r"^\s*pager\s*=.*[|;&`$]", re.IGNORECASE)),
    ("shell_alias", re.compile(r"^\s*[A-Za-z0-9_-]+\s*=\s*!", re.IGNORECASE)),
]

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache"}
MAX_SCAN_FILE_BYTES = 1_048_576  # 1MB 超のバイナリ・巨大ファイルはスキップ


@dataclass
class AuditFinding:
    severity: str  # "HIGH" | "MEDIUM"
    category: str
    path: str
    detail: str


def audit_git_hooks(workspace: Path) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    hooks_dir = workspace / ".git" / "hooks"
    if not hooks_dir.is_dir():
        return findings

    for item in sorted(hooks_dir.iterdir()):
        if not item.is_file() or item.name.endswith(".sample"):
            continue
        is_exec = os.access(item, os.X_OK)
        findings.append(
            AuditFinding(
                severity="HIGH" if is_exec else "MEDIUM",
                category="git_hook",
                path=str(item.relative_to(workspace)),
                detail="非サンプルの Git フックが存在します (ホスト側 git 操作時に自動実行される恐れ)",
            )
        )
    return findings


def audit_git_config(workspace: Path) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    cfg = workspace / ".git" / "config"
    if not cfg.is_file():
        return findings

    try:
        lines = cfg.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return findings

    for idx, line in enumerate(lines, start=1):
        for name, pat in DANGEROUS_GIT_CONFIG_PATTERNS:
            if pat.search(line):
                findings.append(
                    AuditFinding(
                        severity="HIGH",
                        category="git_config",
                        path=f".git/config:{idx}",
                        detail=f"危険な git config 設定 ({name}) が検出されました",
                    )
                )
    return findings


def audit_leaked_secrets(workspace: Path) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    if not workspace.is_dir():
        return findings

    for root, dirs, files in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        root_path = Path(root)
        for fname in files:
            fpath = root_path / fname
            try:
                if fpath.is_symlink() or fpath.stat().st_size > MAX_SCAN_FILE_BYTES:
                    continue
                raw = fpath.read_bytes()
                if b"\x00" in raw[:4096]:  # バイナリファイルは除外
                    continue
                text = raw.decode("utf-8", errors="replace")
            except OSError:
                continue

            for pat_name, pat in SECRET_PATTERNS:
                if pat.search(text):
                    findings.append(
                        AuditFinding(
                            severity="HIGH",
                            category="secret_leak",
                            path=str(fpath.relative_to(workspace)),
                            detail=f"シークレットらしきパターン ({pat_name}) が検出されました",
                        )
                    )
                    break
    return findings


def audit_workspace(workspace: Path) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    findings.extend(audit_git_hooks(workspace))
    findings.extend(audit_git_config(workspace))
    findings.extend(audit_leaked_secrets(workspace))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="セッション後のワークスペース安全監査を実行します。")
    parser.add_argument("workspace", nargs="?", default="workspace", help="監査対象ディレクトリ (既定: workspace)")
    parser.add_argument("--json", action="store_true", help="JSON 形式で結果を出力")
    args = parser.parse_args(argv)

    target = Path(args.workspace).resolve()
    findings = audit_workspace(target)

    if args.json:
        print(
            json.dumps(
                {
                    "workspace": str(target),
                    "status": "fail" if findings else "ok",
                    "count": len(findings),
                    "findings": [asdict(f) for f in findings],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        if not findings:
            print(f"[OK] ワークスペース事後監査に問題はありませんでした: {target}")
        else:
            print(f"[WARN] {len(findings)} 件の要確認項目を検出しました ({target}):")
            for f in findings:
                print(f"  - [{f.severity}] ({f.category}) {f.path}: {f.detail}")

    return 1 if any(f.severity == "HIGH" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
