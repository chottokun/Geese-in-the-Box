"""Control Panel の通信制御バックエンド抽象化 (squid / openshell / hybrid)。"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from app.ocsf_parser import parse_ocsf_lines
from app.squid_service import reconfigure_squid


def _sanitize_rule_name(domain: str) -> str:
    """ドメイン名から OpenShell ルール名を生成する。"""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", domain.strip().lower()).strip("_")
    return f"cp_{cleaned or 'domain'}"


class OpenShellBackend:
    """openshell 0.1.11 CLI 準拠の動的ポリシー制御バックエンド。"""

    def __init__(
        self,
        sandbox_name: str | None = None,
        base_policy_path: str | None = None,
        cli_bin: str = "openshell",
    ) -> None:
        self.sandbox_name = sandbox_name or os.getenv("OPENSHELL_SANDBOX_NAME", "freehand-sandbox")
        self.base_policy_path = base_policy_path or os.getenv("OPENSHELL_BASE_POLICY", "")
        self.cli_bin = cli_bin

    def _run(self, args: list[str]) -> tuple[bool, str]:
        cmd = [self.cli_bin, *args]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                return True, (proc.stdout or "").strip() or "ok"
            err = (proc.stderr or proc.stdout or "").strip()
            return False, f"exit={proc.returncode}: {err}"
        except FileNotFoundError:
            return False, f"{self.cli_bin} CLI が見つかりません。"
        except Exception as exc:
            return False, f"OpenShell 実行エラー: {exc!s}"

    def allow_domain(
        self,
        domain: str,
        port: int = 443,
        rule_name: str | None = None,
        binary: str | None = None,
    ) -> tuple[bool, str]:
        """0.1.11 実フラグでドメイン許可ルールを追加する。"""
        rname = rule_name or _sanitize_rule_name(domain)
        if binary:
            args = [
                "policy",
                "update",
                self.sandbox_name,
                "--rule-name",
                rname,
                "--binary",
                binary,
                "--add-endpoint",
                f"{domain}:{port}:read-only:rest:enforce",
                "--wait",
            ]
        else:
            # 0.1.11 では --any-binary と --add-endpoint の併用不可のため --add-allow を使用
            args = [
                "policy",
                "update",
                self.sandbox_name,
                "--rule-name",
                rname,
                "--any-binary",
                "--add-allow",
                f"{domain}:{port}:GET:/**",
                "--wait",
            ]
        return self._run(args)

    def remove_domain(
        self,
        domain: str,
        port: int = 443,
        rule_name: str | None = None,
    ) -> tuple[bool, str]:
        """0.1.11 実フラグでドメインまたはルールを削除する。"""
        if rule_name:
            args = ["policy", "update", self.sandbox_name, "--remove-rule", rule_name, "--wait"]
        else:
            args = ["policy", "update", self.sandbox_name, "--remove-endpoint", f"{domain}:{port}", "--wait"]
        return self._run(args)

    def block_all(self) -> tuple[bool, str]:
        """全通信遮断ポリシー (network_policies 空) を適用する。"""
        lockdown_yaml = (
            "version: 1\n"
            "filesystem_policy:\n"
            "  include_workdir: true\n"
            "  read_only: [/bin, /usr, /lib, /proc, /dev/urandom, /etc, /var/log]\n"
            "  read_write: [/workspace, /tmp, /dev/null]\n"
            "landlock:\n"
            "  compatibility: best_effort\n"
            "network_policies: {}\n"
        )
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as fp:
                fp.write(lockdown_yaml)
                tmp_path = Path(fp.name)
            return self._run(["policy", "set", self.sandbox_name, "--policy", str(tmp_path)])
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def unblock_all(self) -> tuple[bool, str]:
        """ベースポリシーが指定されていれば復元する。"""
        if not self.base_policy_path:
            return False, "OPENSHELL_BASE_POLICY が未設定のため元ポリシーを自動復元できません。"
        return self._run(["policy", "set", self.sandbox_name, "--policy", self.base_policy_path])

    def get_denied_logs(self, limit: int = 50) -> list[dict[str, str | int | None]]:
        """openshell logs から DENIED 行を抽出して返す。"""
        scan_lines = max(200, limit * 5)
        ok, output = self._run(["logs", self.sandbox_name, "--source", "sandbox", "-n", str(scan_lines)])
        if not ok:
            return []
        events = parse_ocsf_lines(output.splitlines(), only_denied=True)
        return events[-limit:]


class SquidBackend:
    """既存の Squid バックエンドラッパー。"""

    def reconfigure(self) -> tuple[bool, str]:
        return reconfigure_squid()


def get_control_backend_mode() -> str:
    """CONTROL_BACKEND 環境変数を正規化して返す。"""
    mode = os.getenv("CONTROL_BACKEND", "squid").strip().lower()
    if mode in ("squid", "openshell", "hybrid"):
        return mode
    return "squid"
