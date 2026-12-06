#!/usr/bin/env python3
"""
NVIDIA OpenShell ポリシー YAML および gateway.toml の静的セキュリティ検証ツール。
CI / ユニットテストから実行し、危険なワイルドカード許可や生シークレット混入を防ぐ。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import tomllib
import yaml

# 生の API キーやトークン混入を検知するパターン
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
]

# ホストの機密ディレクトリが誤ってマウント／許可されていないかチェック
FORBIDDEN_RW_PATHS = {"/", "/etc", "/root", "/var/run/docker.sock", "/home"}


def validate_policy_dict(data: dict[str, Any], source: str = "<memory>") -> list[str]:
    """ポリシー辞書を検証し、違反メッセージのリストを返す（空なら合格）。"""
    errors: list[str] = []

    if not isinstance(data, dict):
        return [f"{source}: ルート要素はマッピングである必要があります"]

    if data.get("version") != 1:
        errors.append(f"{source}: version は 1 を指定してください")

    # 1. ファイルシステムポリシー検証
    fs_policy = data.get("filesystem_policy")
    if not isinstance(fs_policy, dict):
        errors.append(f"{source}: filesystem_policy セクションが必要です")
    else:
        rw_paths = fs_policy.get("read_write", [])
        if not isinstance(rw_paths, list) or not rw_paths:
            errors.append(f"{source}: filesystem_policy.read_write は空でないリストである必要があります")
        else:
            for p in rw_paths:
                norm = str(p).rstrip("/") or "/"
                if norm in FORBIDDEN_RW_PATHS or ".ssh" in norm or "docker.sock" in norm:
                    errors.append(f"{source}: 危険な read_write パスが含まれています: {p}")

    # 2. プロセス非root実行チェック
    proc = data.get("process")
    if not isinstance(proc, dict) or not proc.get("run_as_user") or proc.get("run_as_user") == "root":
        errors.append(f"{source}: process.run_as_user に非 root ユーザーを指定してください")

    # 3. ネットワークポリシー検証（デフォルト拒否・ワイルドカードホスト禁止・廃止された inference.local 禁止）
    net_policies = data.get("network_policies")
    if not isinstance(net_policies, dict):
        errors.append(f"{source}: network_policies セクションが必要です")
    else:
        for rule_name, rule_body in net_policies.items():
            if not isinstance(rule_body, dict):
                errors.append(f"{source}: network_policies.{rule_name} が不正です")
                continue
            endpoints = rule_body.get("endpoints", [])
            if not isinstance(endpoints, list) or not endpoints:
                errors.append(f"{source}: network_policies.{rule_name}.endpoints が空です")
                continue
            for ep in endpoints:
                host = str(ep.get("host", "")).strip()
                if not host:
                    errors.append(f"{source}: {rule_name} に host 未指定のエンドポイントがあります")
                elif host in {"*", "0.0.0.0", "*.*"} or host.startswith("*."):
                    errors.append(f"{source}: {rule_name} に過剰なワイルドカードホストが指定されています: {host}")
                elif host == "inference.local":
                    errors.append(
                        f"{source}: {rule_name} で OpenShell v0.1.x 廃止済みの inference.local が指定されています"
                    )
            binaries = rule_body.get("binaries", [])
            if not isinstance(binaries, list) or not binaries:
                errors.append(f"{source}: network_policies.{rule_name}.binaries で呼び出し元バイナリを限定してください")

    return errors


def check_no_raw_secrets(text: str, source: str) -> list[str]:
    """テキスト内に生のシークレット文字列が含まれていないか検証する。"""
    errors: list[str] = []
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            errors.append(f"{source}: 生の API キー／トークンとみられる文字列が検出されました")
            break
    return errors


def validate_policy_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    errors = check_no_raw_secrets(text, str(path))
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return errors + [f"{path}: YAML 構文エラー: {exc}"]
    return errors + validate_policy_dict(data, str(path))


def validate_gateway_toml(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    errors = check_no_raw_secrets(text, str(path))
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return errors + [f"{path}: TOML 構文エラー: {exc}"]

    openshell_cfg = data.get("openshell", {})
    gateway_cfg = openshell_cfg.get("gateway", {})
    otlp_cfg = gateway_cfg.get("otlp", {})
    if not otlp_cfg.get("endpoint"):
        errors.append(f"{path}: [openshell.gateway.otlp].endpoint が未設定です")
    if not otlp_cfg.get("ocsf", {}).get("enabled", False):
        errors.append(f"{path}: [openshell.gateway.otlp.ocsf].enabled = true を推奨します")
    return errors


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    openshell_dir = repo_root / "openshell"
    all_errors: list[str] = []

    policy_files = sorted((openshell_dir / "policies").glob("*.yaml"))
    if not policy_files:
        all_errors.append("openshell/policies/*.yaml が見つかりません")

    for pf in policy_files:
        all_errors.extend(validate_policy_file(pf))

    gateway_toml = openshell_dir / "gateway.toml.example"
    if gateway_toml.exists():
        all_errors.extend(validate_gateway_toml(gateway_toml))

    if all_errors:
        for err in all_errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1

    print(f"[OK] OpenShell ポリシー ({len(policy_files)} 件) と gateway.toml.example の検証に合格しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
