#!/usr/bin/env python3
"""OpenShell 0.1.11 準拠のポリシー YAML・gateway.toml 静的検証ツール。"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# 危険な read_write パス（システム領域や Docker ソケット）
FORBIDDEN_RW_PATHS = {
    "/",
    "/bin",
    "/sbin",
    "/usr",
    "/lib",
    "/lib64",
    "/etc",
    "/var/run/docker.sock",
    "/run/docker.sock",
}

SECRET_VALUE_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
]


def validate_policy_dict(data: dict[str, Any], source_name: str = "<memory>") -> list[str]:
    """OpenShell 0.1.11 準拠ポリシー辞書を検証し、エラーメッセージ一覧を返す。"""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{source_name}: ポリシーのルートは YAML マッピングである必要があります。"]

    # 0.1.11 で unknown field となる sandbox: キーを禁止
    if "sandbox" in data:
        errors.append(f"{source_name}: 'sandbox' キーは OpenShell 0.1.11 で非対応 (unknown field) のため禁止されています。")

    if data.get("version") != 1:
        errors.append(f"{source_name}: 'version: 1' が必須です (現在値: {data.get('version')!r})。")

    fs_policy = data.get("filesystem_policy")
    if not isinstance(fs_policy, dict):
        errors.append(f"{source_name}: 'filesystem_policy' マッピングが必須です。")
    else:
        rw_paths = fs_policy.get("read_write") or []
        if not isinstance(rw_paths, list):
            errors.append(f"{source_name}: 'filesystem_policy.read_write' はリストである必要があります。")
        else:
            for p in rw_paths:
                norm = str(p).rstrip("/") or "/"
                if norm in FORBIDDEN_RW_PATHS:
                    errors.append(f"{source_name}: 危険な read_write パス '{p}' が指定されています。")

    net_policies = data.get("network_policies") or {}
    if not isinstance(net_policies, dict):
        errors.append(f"{source_name}: 'network_policies' はマッピングである必要があります。")
    else:
        for rule_key, rule in net_policies.items():
            if not isinstance(rule, dict):
                errors.append(f"{source_name}: network_policies.{rule_key} が不正です。")
                continue
            endpoints = rule.get("endpoints") or []
            for ep in endpoints:
                if not isinstance(ep, dict):
                    continue
                host = str(ep.get("host") or "")
                if not host or "*" in host:
                    errors.append(f"{source_name}: network_policies.{rule_key} にワイルドカードまたは空ホスト '{host}' があります。")

    raw_text = yaml.safe_dump(data, sort_keys=False)
    for pat in SECRET_VALUE_PATTERNS:
        if pat.search(raw_text):
            errors.append(f"{source_name}: 生のシークレットパターンが検出されました。")
            break

    return errors


def validate_provider_profile_dict(data: dict[str, Any], source_name: str = "<memory>") -> list[str]:
    """OpenShell Provider Profile YAML を静的検証する。"""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{source_name}: Provider Profile のルートは YAML マッピングである必要があります。"]

    for req_key in ("id", "display_name", "category", "inference_capable", "credentials", "endpoints", "binaries"):
        if req_key not in data:
            errors.append(f"{source_name}: 必須キー '{req_key}' が不足しています。")

    if data.get("category") != "inference":
        errors.append(f"{source_name}: 'category' は 'inference' である必要があります。")

    endpoints = data.get("endpoints") or []
    if not isinstance(endpoints, list) or not endpoints:
        errors.append(f"{source_name}: 'endpoints' は 1 件以上のリストである必要があります。")
    else:
        for ep in endpoints:
            if not isinstance(ep, dict):
                errors.append(f"{source_name}: endpoint エントリが不正です。")
                continue
            host = str(ep.get("host") or "")
            if not host or "*" in host:
                errors.append(f"{source_name}: endpoint にワイルドカードまたは空ホスト '{host}' があります。")

    raw_text = yaml.safe_dump(data, sort_keys=False)
    for pat in SECRET_VALUE_PATTERNS:
        if pat.search(raw_text):
            errors.append(f"{source_name}: Provider Profile 内に生シークレットパターンが検出されました。")
            break

    return errors


def validate_gateway_toml(path: Path) -> list[str]:
    """gateway.toml.example が Schema Version 2 形式か検査する。"""
    if not path.exists():
        return [f"{path}: ファイルが存在しません。"]
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    if "[openshell]" not in text:
        errors.append(f"{path}: '[openshell]' テーブルが定義されていません。")
    if not re.search(r"(?m)^\s*version\s*=\s*2\s*$", text):
        errors.append(f"{path}: 'version = 2' が定義されていません。")
    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント。引数があれば対象ファイル、省略時は gateway.toml.example と providers/*.yaml を検証。"""
    targets = [Path(arg) for arg in (argv if argv is not None else sys.argv[1:])]
    all_errors: list[str] = []

    if targets:
        for path in targets:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if path.parent.name == "providers":
                all_errors.extend(validate_provider_profile_dict(data, str(path)))
            else:
                all_errors.extend(validate_policy_dict(data, str(path)))
    else:
        gw_path = REPO_ROOT / "openshell" / "gateway.toml.example"
        all_errors.extend(validate_gateway_toml(gw_path))
        providers_dir = REPO_ROOT / "openshell" / "providers"
        if providers_dir.is_dir():
            for p_file in sorted(providers_dir.glob("*.yaml")):
                p_data = yaml.safe_load(p_file.read_text(encoding="utf-8"))
                all_errors.extend(validate_provider_profile_dict(p_data, str(p_file)))

    if all_errors:
        for err in all_errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1

    print("[OK] OpenShell ポリシー・Gateway 設定・Provider Profile の静的検証に合格しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
