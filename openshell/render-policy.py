#!/usr/bin/env python3
"""
openshell/agents.yaml から各エージェント向けの NVIDIA OpenShell v0.1.x ポリシー YAML を生成し、
openshell/validate-policy.py で静的セキュリティ検証を行うジェネレータ。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import yaml

OPENSHELL_DIR = Path(__file__).resolve().parent
AGENTS_YAML = OPENSHELL_DIR / "agents.yaml"


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_policy", OPENSHELL_DIR / "validate-policy.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def load_agents_config(path: Path = AGENTS_YAML) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _dedup(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def render_policy(
    agent: str,
    *,
    profile: str = "default",
    gui: bool = False,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = config or load_agents_config()
    agents = cfg.get("agents", {})
    if agent not in agents:
        raise ValueError(f"未定義のエージェントです: {agent} (利用可能: {', '.join(sorted(agents))})")
    if profile not in ("default", "dev"):
        raise ValueError(f"未定義のポリシープロファイルです: {profile} (default または dev)")

    common = cfg.get("common", {})
    meta = agents[agent]

    read_only = _dedup(list(common.get("read_only", [])) + list(meta.get("read_only", [])))
    read_write = _dedup(
        list(common.get("read_write", []))
        + list(meta.get("read_write", []))
        + (list(common.get("gui_read_write", [])) if gui else [])
    )
    binaries = [{"path": b} for b in meta.get("binaries", [])]

    network_policies: dict[str, Any] = {
        "openai_api": {
            "name": "openai_api",
            "endpoints": [
                {
                    "host": "api.openai.com",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [
                        {"allow": {"method": "POST", "path": "/v1/responses"}},
                        {"allow": {"method": "POST", "path": "/v1/chat/completions"}},
                        {"allow": {"method": "GET", "path": "/v1/models"}},
                    ],
                }
            ],
            "binaries": binaries,
        },
        "anthropic_api": {
            "name": "anthropic_api",
            "endpoints": [
                {
                    "host": "api.anthropic.com",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [{"allow": {"method": "POST", "path": "/v1/messages"}}],
                }
            ],
            "binaries": binaries,
        },
    }

    if profile == "dev":
        network_policies["github_readonly"] = {
            "name": "github_readonly",
            "endpoints": [
                {
                    "host": "api.github.com",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [{"allow": {"method": "GET", "path": "/**"}}],
                },
                {
                    "host": "github.com",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [{"allow": {"method": "GET", "path": "/**"}}],
                },
            ],
            "binaries": [{"path": "/usr/bin/git"}, {"path": "/usr/bin/curl"}],
        }
        network_policies["pypi_readonly"] = {
            "name": "pypi_readonly",
            "endpoints": [
                {
                    "host": "pypi.org",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [{"allow": {"method": "GET", "path": "/**"}}],
                },
                {
                    "host": "files.pythonhosted.org",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "enforce",
                    "tls": "terminate",
                    "rules": [{"allow": {"method": "GET", "path": "/**"}}],
                },
            ],
            "binaries": [{"path": "/usr/local/bin/uv"}, {"path": "/usr/bin/python3"}],
        }

    mode_suffix = "gui" if gui else "cli"
    return {
        "version": 1,
        "sandbox": {
            "name": f"{agent}-{profile}-{mode_suffix}",
            "description": f"{agent} 向け OpenShell ポリシー ({profile} / {mode_suffix})",
        },
        "filesystem_policy": {
            "include_workdir": True,
            "read_only": read_only,
            "read_write": read_write,
        },
        "landlock": {"compatibility": "best_effort"},
        "process": {"run_as_user": "sandboxuser", "run_as_group": "sandboxuser"},
        "network_policies": network_policies,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="全エージェント共通 OpenShell ポリシー生成・検証ツール")
    parser.add_argument("--agent", help="対象エージェント名 (goose, opencode, openclaw, dsh, hermes, freehand)")
    parser.add_argument("--profile", default="default", choices=["default", "dev"], help="ポリシープロファイル")
    parser.add_argument("--gui", action="store_true", help="noVNC/GUI 向け RW パス (/dev/shm, ~/.cache 等) を付与")
    parser.add_argument("--output", help="出力先 YAML パス (未指定時は標準出力)")
    parser.add_argument("--print-meta", action="store_true", help="エージェントの起動メタデータ JSON を出力")
    parser.add_argument("--validate-all", action="store_true", help="全エージェント×全モードを生成して静的検証する")
    args = parser.parse_args(argv)

    cfg = load_agents_config()
    validator = _load_validator()

    if args.validate_all:
        errors: list[str] = []
        count = 0
        for agent_name in sorted(cfg.get("agents", {})):
            for prof in ("default", "dev"):
                for is_gui in (False, True):
                    pol = render_policy(agent_name, profile=prof, gui=is_gui, config=cfg)
                    errs = validator.validate_policy_dict(
                        pol, source=f"{agent_name}:{prof}:{'gui' if is_gui else 'cli'}"
                    )
                    errors.extend(errs)
                    count += 1
        if errors:
            for e in errors:
                print(f"[FAIL] {e}", file=sys.stderr)
            return 1
        print(f"[OK] 全 {count} パターンの OpenShell ポリシー生成・静的検証に合格しました。")
        return 0

    if not args.agent:
        parser.error("--agent または --validate-all を指定してください")

    if args.print_meta:
        meta = cfg["agents"][args.agent]
        print(json.dumps(meta, ensure_ascii=False))
        return 0

    policy = render_policy(args.agent, profile=args.profile, gui=args.gui, config=cfg)
    errs = validator.validate_policy_dict(policy, source=f"{args.agent}:{args.profile}")
    if errs:
        for e in errs:
            print(f"[FAIL] {e}", file=sys.stderr)
        return 1

    rendered = yaml.safe_dump(policy, sort_keys=False, allow_unicode=True)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
