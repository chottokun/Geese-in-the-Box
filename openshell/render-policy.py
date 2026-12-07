#!/usr/bin/env python3
"""OpenShell 0.1.11 準拠のエージェント別ポリシー生成スクリプト。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
AGENTS_YAML = SCRIPT_DIR / "agents.yaml"


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_policy", SCRIPT_DIR / "validate-policy.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_agents(path: Path = AGENTS_YAML) -> dict[str, dict[str, Any]]:
    """agents.yaml を読み込み、エージェント定義辞書を返す。"""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    agents = data.get("agents") or {}
    if not isinstance(agents, dict):
        raise ValueError("agents.yaml の 'agents' はマッピングである必要があります。")
    return agents


def build_policy(
    agent_name: str,
    agent_cfg: dict[str, Any],
    profile: str = "default",
    provider_managed: bool = False,
) -> dict[str, Any]:
    """OpenShell 0.1.11 実スキーマ準拠のポリシー辞書を構築する (sandbox: キーは使用しない)。"""
    if profile not in ("default", "dev"):
        raise ValueError(f"未対応のプロファイル: {profile}")

    binaries = [{"path": str(p)} for p in (agent_cfg.get("binaries") or [])]
    extra_ro = [str(p) for p in (agent_cfg.get("read_only") or [])]
    base_ro = [
        "/bin",
        "/usr",
        "/lib",
        "/proc",
        "/dev/urandom",
        "/etc",
        "/var/log",
    ]
    read_only = list(dict.fromkeys([*base_ro, *extra_ro]))
    extra_rw = [str(p) for p in (agent_cfg.get("read_write") or [])]
    read_write = list(dict.fromkeys(["/workspace", "/tmp", "/dev/null", *extra_rw]))

    llm_hosts = [
        ("openai_api", "api.openai.com"),
        ("anthropic_api", "api.anthropic.com"),
        ("gemini_api", "generativelanguage.googleapis.com"),
    ]

    network_policies: dict[str, Any] = {}
    if not provider_managed:
        for rule_name, host in llm_hosts:
            rule: dict[str, Any] = {
                "name": rule_name,
                "endpoints": [
                    {
                        "host": host,
                        "port": 443,
                        "protocol": "rest",
                        "enforcement": "enforce",
                        "access": "full",
                    }
                ],
            }
            if binaries:
                rule["binaries"] = binaries
            network_policies[rule_name] = rule

    if profile == "dev":
        dev_hosts = [
            ("github_ro", "api.github.com"),
            ("pypi_ro", "pypi.org"),
            ("pypi_files_ro", "files.pythonhosted.org"),
        ]
        for rule_name, host in dev_hosts:
            network_policies[rule_name] = {
                "name": rule_name,
                "endpoints": [
                    {
                        "host": host,
                        "port": 443,
                        "protocol": "rest",
                        "enforcement": "enforce",
                        "rules": [{"allow": {"method": "GET", "path": "/**"}}],
                    }
                ],
            }

    return {
        "version": 1,
        "filesystem_policy": {
            "include_workdir": True,
            "read_only": read_only,
            "read_write": read_write,
        },
        "landlock": {
            "compatibility": "best_effort",
        },
        "network_policies": network_policies,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント。"""
    parser = argparse.ArgumentParser(description="OpenShell 0.1.11 ポリシー生成ツール")
    parser.add_argument("--agent", help="対象エージェント名")
    parser.add_argument("--profile", default="default", choices=["default", "dev"], help="ポリシープロファイル")
    parser.add_argument("--output", help="出力先 YAML ファイルパス (省略時は標準出力)")
    parser.add_argument("--print-meta", action="store_true", help="エージェントメタデータを JSON 出力")
    parser.add_argument("--provider-managed", action="store_true", help="LLM 通信をアタッチ済み Provider のみに限定 (ベースポリシーの商用 LLM 一括許可を抑止)")
    parser.add_argument("--validate-all", action="store_true", help="全エージェント×全プロファイルを生成・静的検証")
    args = parser.parse_args(argv)

    agents = load_agents()
    validator = _load_validator()

    if args.validate_all:
        all_errors: list[str] = []
        count = 0
        for agent_name, cfg in agents.items():
            for prof in ("default", "dev"):
                pol = build_policy(agent_name, cfg, prof)
                all_errors.extend(validator.validate_policy_dict(pol, f"{agent_name}:{prof}"))
                count += 1
        all_errors.extend(validator.validate_gateway_toml(SCRIPT_DIR / "gateway.toml.example"))
        if all_errors:
            for err in all_errors:
                print(f"[ERROR] {err}", file=sys.stderr)
            return 1
        print(f"[OK] 全 {count} パターンのポリシー生成・静的検証に合格しました。")
        return 0

    if not args.agent or args.agent not in agents:
        parser.error(f"--agent には次のいずれかを指定してください: {', '.join(agents.keys())}")

    cfg = agents[args.agent]
    if args.print_meta:
        print(json.dumps(cfg, ensure_ascii=False))
        return 0

    policy = build_policy(args.agent, cfg, args.profile, provider_managed=args.provider_managed)
    errors = validator.validate_policy_dict(policy, f"{args.agent}:{args.profile}")
    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1

    rendered = yaml.safe_dump(policy, sort_keys=False, allow_unicode=True)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
