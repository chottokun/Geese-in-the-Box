"""OpenShell Provider Profile カタログ・setup-providers.sh・--provider-managed の単体テスト。"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_provider_profiles_valid_and_no_secrets():
    """openshell/providers/*.yaml 全 5 ファイルがスキーマ・セキュリティ検証に合格すること。"""
    vp = _load_module("validate_policy", "openshell/validate-policy.py")
    providers_dir = REPO_ROOT / "openshell" / "providers"
    expected_ids = {"openai", "anthropic", "gemini", "openrouter", "local-openai"}
    found_ids: set[str] = set()

    for path in sorted(providers_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert vp.validate_provider_profile_dict(data, str(path)) == []
        found_ids.add(data["id"])

    assert found_ids == expected_ids


def test_validate_provider_profile_rejects_bad_inputs():
    """必須キー不足・ワイルドカード・生シークレットを拒否すること。"""
    vp = _load_module("validate_policy", "openshell/validate-policy.py")

    missing = {"id": "x", "category": "inference"}
    assert vp.validate_provider_profile_dict(missing)

    wildcard = {
        "id": "x",
        "display_name": "X",
        "category": "inference",
        "inference_capable": True,
        "credentials": [],
        "endpoints": [{"host": "*.openai.com", "port": 443}],
        "binaries": ["/usr/bin/python3"],
    }
    assert any("ワイルドカード" in e for e in vp.validate_provider_profile_dict(wildcard))

    secret = {
        "id": "x",
        "display_name": "X",
        "category": "inference",
        "inference_capable": True,
        "credentials": [{"name": "sk-1234567890abcdefghijklmnop"}],
        "endpoints": [{"host": "api.openai.com", "port": 443}],
        "binaries": ["/usr/bin/python3"],
    }
    assert any("シークレット" in e for e in vp.validate_provider_profile_dict(secret))


def test_provider_managed_suppresses_blanket_llm_rules_and_run_agent_passes_provider():
    """--provider-managed で商用 LLM 一括許可が抑止され、run-agent.sh が --provider を付与すること。"""
    rp = _load_module("render_policy", "openshell/render-policy.py")
    agents = rp.load_agents()

    managed_pol = rp.build_policy("freehand", agents["freehand"], "default", provider_managed=True)
    assert managed_pol["network_policies"] == {}

    default_pol = rp.build_policy("freehand", agents["freehand"], "default", provider_managed=False)
    assert "openai_api" in default_pol["network_policies"]

    run_sh = str(REPO_ROOT / "openshell" / "run-agent.sh")
    env = dict(os.environ, DRY_RUN="1", OPENSHELL_PROVIDER="local-openai")
    res = subprocess.run([run_sh, "freehand"], env=env, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert "--provider local-openai" in res.stdout


def test_setup_providers_sh_syntax_and_dry_run_bare_key_only():
    """setup-providers.sh の構文と --dry-run で bare key 形式のみ出力され生値が漏れないこと。"""
    script = REPO_ROOT / "openshell" / "setup-providers.sh"
    assert script.exists()
    res_syn = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert res_syn.returncode == 0, res_syn.stderr

    dummy_val = "sk-dummy-secret-do-not-print-1234567890"
    env = dict(os.environ, OPENAI_API_KEY=dummy_val, LOCAL_LLM_API_KEY="ollama")
    res_dry = subprocess.run([str(script), "--dry-run"], env=env, capture_output=True, text=True, check=False)
    assert res_dry.returncode == 0, res_dry.stderr
    assert "--credential OPENAI_API_KEY" in res_dry.stdout
    assert "--credential LOCAL_LLM_API_KEY" in res_dry.stdout
    assert dummy_val not in res_dry.stdout
    assert dummy_val not in res_dry.stderr
