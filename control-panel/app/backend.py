"""
制御バックエンド抽象化レイヤ (Squid / NVIDIA OpenShell / Hybrid)。
UI や API エンドポイントから実行基盤の差異を切り離し、
CONTROL_BACKEND=squid|openshell|hybrid で統一的に通信制御を行う。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from app.squid_service import reconfigure_squid

logger = logging.getLogger("control-panel")


@dataclass
class BackendResult:
    ok: bool
    backend: str
    message: str


class ControlBackend(ABC):
    name: str

    @abstractmethod
    def apply_block_all(self) -> BackendResult:
        """緊急キルスイッチ: 全外部通信を遮断する。"""

    @abstractmethod
    def apply_unblock_all(self) -> BackendResult:
        """緊急キルスイッチを解除し、通常ポリシーへ戻す。"""

    @abstractmethod
    def allow_domain(self, domain: str, *, temporary: bool = False) -> BackendResult:
        """指定ドメインの外部通信を許可する。"""

    @abstractmethod
    def revoke_domain(self, domain: str) -> BackendResult:
        """指定ドメインの許可を取り消す。"""

    @abstractmethod
    def reload(self) -> BackendResult:
        """現在のポリシー設定を再適用する。"""

    @abstractmethod
    def info(self) -> dict:
        """ダッシュボード向けのバックエンド稼働情報を返す。"""


class SquidBackend(ControlBackend):
    name = "squid"

    def apply_block_all(self) -> BackendResult:
        ok, msg = reconfigure_squid()
        return BackendResult(ok=ok, backend=self.name, message=msg)

    def apply_unblock_all(self) -> BackendResult:
        ok, msg = reconfigure_squid()
        return BackendResult(ok=ok, backend=self.name, message=msg)

    def allow_domain(self, domain: str, *, temporary: bool = False) -> BackendResult:
        ok, msg = reconfigure_squid()
        return BackendResult(ok=ok, backend=self.name, message=msg)

    def revoke_domain(self, domain: str) -> BackendResult:
        ok, msg = reconfigure_squid()
        return BackendResult(ok=ok, backend=self.name, message=msg)

    def reload(self) -> BackendResult:
        ok, msg = reconfigure_squid()
        return BackendResult(ok=ok, backend=self.name, message=msg)

    def info(self) -> dict:
        return {
            "backend": self.name,
            "docker_socket_present": os.path.exists("/var/run/docker.sock"),
            "container": os.getenv("SQUID_CONTAINER_NAME", "egress-proxy"),
        }


CommandRunner = Callable[[list[str]], tuple[int, str]]


def _default_command_runner(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def _sanitize_rule_name(domain: str) -> str:
    clean = "".join(c if c.isalnum() else "_" for c in domain.lower()).strip("_")
    return f"geese_wl_{clean[:48]}" if clean else "geese_wl_rule"


class OpenShellBackend(ControlBackend):
    """
    NVIDIA OpenShell v0.1.x 向け制御バックエンド。
    `openshell policy update` / `openshell policy set` を用いて、実行中サンドボックスの
    ネットワークポリシーを動的に更新・遮断する。
    """

    name = "openshell"

    def __init__(
        self,
        sandbox_name: str | None = None,
        base_policy_path: str | None = None,
        deny_all_policy_path: str | None = None,
        runner: CommandRunner | None = None,
    ) -> None:
        self.sandbox_name = sandbox_name or os.getenv("OPENSHELL_SANDBOX_NAME", "freehand-sandbox")
        self.base_policy_path = base_policy_path or os.getenv(
            "OPENSHELL_BASE_POLICY", "/app/openshell/policies/freehand-default.yaml"
        )
        self.deny_all_policy_path = deny_all_policy_path or os.getenv("OPENSHELL_DENY_ALL_POLICY", "")
        self._runner = runner or _default_command_runner

    def _cli_available(self) -> bool:
        return shutil.which("openshell") is not None

    def _run(self, args: list[str]) -> BackendResult:
        if self._runner is _default_command_runner and not self._cli_available():
            msg = "openshell CLI が見つかりません (ローカルテストまたは未導入環境のためスキップ)"
            logger.warning(msg)
            return BackendResult(ok=True, backend=self.name, message=msg)

        try:
            code, output = self._runner(["openshell", *args])
            if code == 0:
                return BackendResult(ok=True, backend=self.name, message=output or "OpenShell ポリシーを更新しました")
            return BackendResult(
                ok=False,
                backend=self.name,
                message=f"OpenShell コマンド失敗 (Exit: {code}): {output}",
            )
        except Exception as exc:
            return BackendResult(ok=False, backend=self.name, message=f"OpenShell 呼び出しエラー: {exc}")

    def apply_block_all(self) -> BackendResult:
        if self.deny_all_policy_path and os.path.exists(self.deny_all_policy_path):
            return self._run(["policy", "set", self.sandbox_name, "--policy", self.deny_all_policy_path])
        return self._run(["policy", "update", self.sandbox_name, "--clear-network-policies"])

    def apply_unblock_all(self) -> BackendResult:
        if self.base_policy_path and os.path.exists(self.base_policy_path):
            return self._run(["policy", "set", self.sandbox_name, "--policy", self.base_policy_path])
        return self._run(["policy", "get", self.sandbox_name])

    def allow_domain(self, domain: str, *, temporary: bool = False) -> BackendResult:
        host = domain.lstrip(".")
        rule_name = _sanitize_rule_name(host)
        return self._run(
            [
                "policy",
                "update",
                self.sandbox_name,
                "--rule-name",
                rule_name,
                "--allow-host",
                host,
                "--port",
                "443",
            ]
        )

    def revoke_domain(self, domain: str) -> BackendResult:
        host = domain.lstrip(".")
        rule_name = _sanitize_rule_name(host)
        return self._run(
            [
                "policy",
                "update",
                self.sandbox_name,
                "--remove-rule",
                rule_name,
            ]
        )

    def reload(self) -> BackendResult:
        if self.base_policy_path and os.path.exists(self.base_policy_path):
            return self._run(["policy", "set", self.sandbox_name, "--policy", self.base_policy_path])
        return self._run(["status"])

    def info(self) -> dict:
        return {
            "backend": self.name,
            "sandbox_name": self.sandbox_name,
            "cli_available": self._cli_available(),
            "base_policy_path": self.base_policy_path,
        }


class HybridBackend(ControlBackend):
    """Squid と OpenShell の双方へ制御操作を同期適用する移行期向けバックエンド。"""

    name = "hybrid"

    def __init__(self, squid: SquidBackend | None = None, openshell: OpenShellBackend | None = None) -> None:
        self.squid = squid or SquidBackend()
        self.openshell = openshell or OpenShellBackend()

    def _combine(self, r1: BackendResult, r2: BackendResult) -> BackendResult:
        return BackendResult(
            ok=r1.ok and r2.ok,
            backend=self.name,
            message=f"[squid] {r1.message} | [openshell] {r2.message}",
        )

    def apply_block_all(self) -> BackendResult:
        return self._combine(self.squid.apply_block_all(), self.openshell.apply_block_all())

    def apply_unblock_all(self) -> BackendResult:
        return self._combine(self.squid.apply_unblock_all(), self.openshell.apply_unblock_all())

    def allow_domain(self, domain: str, *, temporary: bool = False) -> BackendResult:
        return self._combine(
            self.squid.allow_domain(domain, temporary=temporary),
            self.openshell.allow_domain(domain, temporary=temporary),
        )

    def revoke_domain(self, domain: str) -> BackendResult:
        return self._combine(self.squid.revoke_domain(domain), self.openshell.revoke_domain(domain))

    def reload(self) -> BackendResult:
        return self._combine(self.squid.reload(), self.openshell.reload())

    def info(self) -> dict:
        return {
            "backend": self.name,
            "squid": self.squid.info(),
            "openshell": self.openshell.info(),
        }


def get_control_backend(backend_name: str | None = None) -> ControlBackend:
    """環境変数 CONTROL_BACKEND (既定: squid) に応じたバックエンドインスタンスを返す。"""
    mode = (backend_name or os.getenv("CONTROL_BACKEND", "squid")).strip().lower()
    if mode == "openshell":
        return OpenShellBackend()
    if mode == "hybrid":
        return HybridBackend()
    return SquidBackend()
