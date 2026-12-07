"""Control Panel の OpenShell 0.1.11 制御バックエンド。"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

import yaml

from app.ocsf_parser import parse_ocsf_lines

_DEFAULT_DATA_DIR = str(Path(__file__).resolve().parents[2] / "data")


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
            # binary 未指定時は --add-endpoint で新規エンドポイントを追加する (--any-binary とは併用不可)
            args = [
                "policy",
                "update",
                self.sandbox_name,
                "--rule-name",
                rname,
                "--add-endpoint",
                f"{domain}:{port}:read-only:rest:enforce",
                "--wait",
            ]
        return self._run(args)

    def remove_domain(
        self,
        domain: str,
        port: int = 443,
        rule_name: str | None = None,
    ) -> tuple[bool, str]:
        """0.1.11 実フラグでドメインまたはルールを削除する (allow_domain と対称に cp_<domain> を削除)。"""
        rname = rule_name or _sanitize_rule_name(domain)
        args = ["policy", "update", self.sandbox_name, "--remove-rule", rname, "--wait"]
        return self._run(args)

    def _resolve_base_policy_path(self) -> str:
        if self.base_policy_path and Path(self.base_policy_path).is_file():
            return self.base_policy_path
        data_dir = os.getenv("DATA_DIR", _DEFAULT_DATA_DIR)
        fallback = Path(data_dir) / f"last-policy-{self.sandbox_name}.yaml"
        if fallback.is_file():
            return str(fallback)
        return ""

    def block_all(self) -> tuple[bool, str]:
        """全通信遮断ポリシー (filesystem_policy を維持しつつ network_policies を空) を適用する。"""
        base_path = self._resolve_base_policy_path()
        if base_path:
            try:
                pol_data = yaml.safe_load(Path(base_path).read_text(encoding="utf-8")) or {}
                if isinstance(pol_data, dict):
                    pol_data["network_policies"] = {}
                    lockdown_yaml = yaml.safe_dump(pol_data, sort_keys=False, allow_unicode=True)
                else:
                    lockdown_yaml = ""
            except Exception:
                lockdown_yaml = ""
        else:
            lockdown_yaml = ""

        if not lockdown_yaml:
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
        """ベースポリシーが指定されているか、last-policy が存在すれば復元する。"""
        policy_path = self._resolve_base_policy_path()
        if not policy_path:
            return False, "OPENSHELL_BASE_POLICY および data/last-policy-*.yaml が未設定のため元ポリシーを自動復元できません。"
        return self._run(["policy", "set", self.sandbox_name, "--policy", policy_path])

    def get_denied_logs(self, limit: int = 50) -> list[dict[str, str | int | None]]:
        """openshell logs から DENIED 行を抽出して返す。"""
        scan_lines = max(200, limit * 5)
        ok, output = self._run(["logs", self.sandbox_name, "--source", "sandbox", "-n", str(scan_lines)])
        if not ok:
            return []
        events = parse_ocsf_lines(output.splitlines(), only_denied=True)
        return events[-limit:]
