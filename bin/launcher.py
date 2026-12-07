#!/usr/bin/env python3
"""Geese-in-the-Box v2 インタラクティブ CLI ランチャー (OpenShell 専任)。"""

from __future__ import annotations

import os
import subprocess
import sys

try:
    import questionary
    from rich.console import Console
    from rich.panel import Panel
except ImportError:
    print("必要なパッケージがインストールされていません。")
    print("実行方法: uv run --with questionary --with rich python bin/launcher.py")
    sys.exit(1)

console = Console()

AGENT_ACTIONS: dict[str, tuple[str, bool]] = {
    "run_freehand_cli": ("freehand", False),
    "run_goose_cli": ("goose", False),
    "run_opencode_cli": ("opencode", False),
    "run_openclaw_cli": ("openclaw", False),
    "run_openclaw_web": ("openclaw", True),
    "run_dsh_cli": ("dsh", False),
    "run_dsh_web": ("dsh", True),
    "run_hermes_cli": ("hermes", False),
}


def build_command(
    action: str,
    use_gpu: bool = False,
    policy_profile: str = "default",
    dry_run: bool = False,
    provider: str | None = None,
) -> tuple[dict[str, str], list[str]]:
    """選択されたアクションに対応する環境変数とコマンドリストを生成する。"""
    env_updates: dict[str, str] = {}
    if use_gpu:
        env_updates["USE_GPU"] = "1"
    if dry_run:
        env_updates["DRY_RUN"] = "1"

    if action in AGENT_ACTIONS:
        agent, expose_web = AGENT_ACTIONS[action]
        env_updates["AGENT"] = agent
        env_updates["POLICY_PROFILE"] = policy_profile
        if expose_web:
            env_updates["EXPOSE_WEB"] = "1"
        if provider and provider != "none":
            env_updates["OPENSHELL_PROVIDER"] = provider
        return env_updates, ["make", "openshell-run"]

    if action == "control":
        return env_updates, ["make", "control"]
    if action == "build_verified":
        return env_updates, ["make", "build-verified"]
    if action == "audit_workspace":
        return env_updates, ["make", "audit-workspace"]
    if action == "openshell_validate":
        return env_updates, ["make", "openshell-validate"]
    if action == "openshell_verify_e2e":
        return env_updates, ["make", "openshell-verify-e2e"]
    if action == "test_unit":
        return env_updates, ["make", "test-unit"]

    raise ValueError(f"不明なアクションです: {action}")


def main() -> None:
    """対話式 TUI ランチャーを起動する。"""
    console.print(
        Panel.fit(
            "[bold cyan]Geese-in-the-Box v2 Interactive Launcher (OpenShell)[/bold cyan]\n"
            "OpenShell サンドボックスでのエージェント起動および検証・監査を実行します。",
            title="🚀 Welcome",
        )
    )

    menu_choices = [
        questionary.Choice("🚀 FreeHand (OpenShell CLI)", value="run_freehand_cli"),
        questionary.Choice("🚀 Goose (OpenShell CLI)", value="run_goose_cli"),
        questionary.Choice("🚀 OpenCode (OpenShell CLI)", value="run_opencode_cli"),
        questionary.Choice("🚀 OpenClaw (OpenShell CLI)", value="run_openclaw_cli"),
        questionary.Choice("🌐 OpenClaw Web UI (--expose :18789)", value="run_openclaw_web"),
        questionary.Choice("🚀 DeepSeek Harness dsh (OpenShell CLI)", value="run_dsh_cli"),
        questionary.Choice("🌐 DeepSeek Harness dsh Web UI (--expose :4000)", value="run_dsh_web"),
        questionary.Choice("🚀 Hermes (OpenShell CLI)", value="run_hermes_cli"),
        questionary.Separator(),
        questionary.Choice("🎛️  Control Panel の起動 (make control)", value="control"),
        questionary.Choice("📦 検証済み軽量 CLI イメージビルド (make build-verified)", value="build_verified"),
        questionary.Choice("🔍 ワークスペース事後監査 (make audit-workspace)", value="audit_workspace"),
        questionary.Choice("🛡️  OpenShell ポリシー静的検証 (make openshell-validate)", value="openshell_validate"),
        questionary.Choice("🧪 OpenShell 実機 E2E 検証 (make openshell-verify-e2e)", value="openshell_verify_e2e"),
        questionary.Choice("❌ 終了", value="exit"),
    ]

    action = questionary.select("実行する操作を選択してください:", choices=menu_choices).ask()
    if not action or action == "exit":
        console.print("終了します。")
        return

    use_gpu = False
    policy_profile = "default"
    provider: str | None = None
    if action in AGENT_ACTIONS:
        use_gpu = bool(questionary.confirm("NVIDIA GPU パススルーを有効にしますか？ (USE_GPU=1)", default=False).ask())
        policy_profile = (
            questionary.select(
                "ポリシープロファイルを選択してください:",
                choices=["default", "dev"],
                default="default",
            ).ask()
            or "default"
        )
        selected_provider = questionary.select(
            "境界注入プロバイダ (OPENSHELL_PROVIDER) を選択してください:",
            choices=[
                questionary.Choice("なし (ベースポリシーのみ)", value="none"),
                questionary.Choice("openai", value="openai"),
                questionary.Choice("anthropic", value="anthropic"),
                questionary.Choice("gemini", value="gemini"),
                questionary.Choice("openrouter", value="openrouter"),
                questionary.Choice("local-openai (Ollama 等ローカル閉域)", value="local-openai"),
            ],
            default="none",
        ).ask()
        if selected_provider and selected_provider != "none":
            provider = selected_provider

    env_updates, cmd = build_command(
        action,
        use_gpu=use_gpu,
        policy_profile=policy_profile,
        provider=provider,
    )
    env = os.environ.copy()
    env.update(env_updates)

    console.print(f"\n[bold green]▶ 実行:[/bold green] {' '.join(cmd)} (env: {env_updates})")
    try:
        subprocess.run(cmd, env=env, check=True)
    except subprocess.CalledProcessError as exc:
        console.print(f"[bold red]終了コード {exc.returncode} で終了しました。[/bold red]")
        sys.exit(exc.returncode)
    except KeyboardInterrupt:
        console.print("\n[yellow]中断されました。[/yellow]")


if __name__ == "__main__":
    main()
