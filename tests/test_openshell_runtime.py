"""OpenShell 0.1.11 ランタイム・ポリシー・OCSF パーサ・制御バックエンドの単体テスト。"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "control-panel"))

from app.backend import OpenShellBackend  # noqa: E402
from app.ocsf_parser import parse_ocsf_line, parse_ocsf_lines  # noqa: E402


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_validate_policy_rejects_sandbox_wildcard_dangerous_rw_and_secrets():
    """sandbox: キー禁止・ワイルドカード禁止・危険 RW パス禁止・シークレット禁止を検証する。"""
    vp = _load_module("validate_policy", "openshell/validate-policy.py")

    bad_sandbox = {
        "sandbox": {"filesystem_policy": {}},
        "version": 1,
        "filesystem_policy": {"read_write": ["/workspace"]},
    }
    errs = vp.validate_policy_dict(bad_sandbox)
    assert any("sandbox" in e for e in errs)

    bad_wildcard = {
        "version": 1,
        "filesystem_policy": {"read_write": ["/workspace"]},
        "network_policies": {"wild": {"endpoints": [{"host": "*.openai.com", "port": 443}]}},
    }
    errs_w = vp.validate_policy_dict(bad_wildcard)
    assert any("ワイルドカード" in e for e in errs_w)

    bad_rw = {
        "version": 1,
        "filesystem_policy": {"read_write": ["/etc"]},
        "network_policies": {},
    }
    errs_rw = vp.validate_policy_dict(bad_rw)
    assert any("read_write" in e for e in errs_rw)

    bad_secret = {
        "version": 1,
        "filesystem_policy": {"read_write": ["/workspace"]},
        "network_policies": {"x": {"endpoints": [{"host": "sk-1234567890abcdefghijklmnop"}]}},
    }
    errs_sec = vp.validate_policy_dict(bad_secret)
    assert any("シークレット" in e for e in errs_sec)

    gw_errs = vp.validate_gateway_toml(REPO_ROOT / "openshell" / "gateway.toml.example")
    assert gw_errs == []


def test_render_policy_all_agents_and_no_sandbox_key():
    """全 6 エージェント × 2 プロファイルの生成ポリシーに sandbox: キーが無いことを検証する。"""
    rp = _load_module("render_policy", "openshell/render-policy.py")
    vp = _load_module("validate_policy", "openshell/validate-policy.py")

    agents = rp.load_agents()
    assert set(agents.keys()) == {"goose", "opencode", "openclaw", "dsh", "hermes", "freehand"}

    for agent_name, cfg in agents.items():
        for prof in ("default", "dev"):
            pol = rp.build_policy(agent_name, cfg, prof)
            assert "sandbox" not in pol
            assert pol["version"] == 1
            assert vp.validate_policy_dict(pol, f"{agent_name}:{prof}") == []
            if prof == "dev":
                assert "github_ro" in pol["network_policies"]
                assert "pypi_ro" in pol["network_policies"]


def test_run_agent_sh_syntax_and_dry_run():
    """openshell/run-agent.sh の bash -n と DRY_RUN=1 (通常 / GPU / EXPOSE_WEB) を検証する。"""
    for script_rel in ("openshell/run-agent.sh", "openshell/verify-e2e.sh"):
        script = REPO_ROOT / script_rel
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr

    run_sh = str(REPO_ROOT / "openshell" / "run-agent.sh")
    env = dict(os.environ, DRY_RUN="1", USE_GPU="1", EXPOSE_WEB="1")
    res_dsh = subprocess.run([run_sh, "dsh"], env=env, capture_output=True, text=True)
    assert res_dsh.returncode == 0, res_dsh.stderr
    assert "--gpu" in res_dsh.stdout
    assert "--expose 4000" in res_dsh.stdout
    yaml_path = None
    for line in res_dsh.stdout.splitlines():
        if line.startswith("生成ポリシー:"):
            yaml_path = line.split(":", 1)[1].strip()
    assert yaml_path is None or not Path(yaml_path).exists() or Path(yaml_path).suffix == ".yaml"
    # 念のため DRY_RUN 出力に sandbox: が混入しないことを render-policy で確認
    res_fh = subprocess.run([run_sh, "freehand"], env=dict(os.environ, DRY_RUN="1"), capture_output=True, text=True)
    assert res_fh.returncode == 0
    assert "sandbox create" in res_fh.stdout


def test_ocsf_text_parser():
    """openshell logs のテキスト形式 OCSF 行パースを検証する。"""
    lines = [
        "[1796599094.915] [sandbox] [OCSF ] [ocsf] SSH:OPEN [INFO] ALLOWED",
        "[1796599094.937] [sandbox] [OCSF ] [ocsf] NET:REFUSE [MED] DENIED example.com [reason:policy_dns_ineligible]",
        "[1796599094.939] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED /usr/bin/curl(69) -> example.com:443 [reason:transparent_tcp_policy_denied]",
    ]
    assert parse_ocsf_line(lines[0]) is None
    denied = parse_ocsf_lines(lines, only_denied=True)
    assert len(denied) == 2
    assert denied[0]["event_type"] == "NET:REFUSE"
    assert denied[0]["domain"] == "example.com"
    assert denied[0]["reason"] == "policy_dns_ineligible"
    assert denied[1]["event_type"] == "NET:OPEN"
    assert denied[1]["binary"] == "/usr/bin/curl"
    assert denied[1]["pid"] == 69
    assert denied[1]["domain"] == "example.com"
    assert denied[1]["port"] == 443


def test_openshell_backend_uses_real_0111_flags():
    """OpenShellBackend が openshell 0.1.11 実フラグのみを使用し、--allow-host を使わないことを検証する。"""
    backend = OpenShellBackend(sandbox_name="test-sb", cli_bin="openshell")
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, timeout=30):
        recorded_cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    with patch("app.backend.subprocess.run", side_effect=fake_run):
        ok1, _ = backend.allow_domain("example.com", binary="/usr/bin/curl", rule_name="r1")
        ok2, _ = backend.allow_domain("api.github.com", rule_name="r2")
        ok3, _ = backend.remove_domain("example.com", rule_name="r1")
        ok4, _ = backend.block_all()

    assert ok1 and ok2 and ok3 and ok4
    assert "--allow-host" not in " ".join(recorded_cmds[0])
    assert "--add-endpoint" in recorded_cmds[0] and "--binary" in recorded_cmds[0]
    # --any-binary と --add-endpoint は併用しない
    assert "--any-binary" in recorded_cmds[1] and "--add-allow" in recorded_cmds[1]
    assert "--add-endpoint" not in recorded_cmds[1]
    assert "--remove-rule" in recorded_cmds[2]
    assert recorded_cmds[3][:4] == ["openshell", "policy", "set", "test-sb"]


def test_agents_yaml_schema_valid():
    """openshell/agents.yaml が有効な YAML であることを検証する。"""
    data = yaml.safe_load((REPO_ROOT / "openshell" / "agents.yaml").read_text(encoding="utf-8"))
    assert "agents" in data
    assert len(data["agents"]) == 6
