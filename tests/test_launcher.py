import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bin")))

import launcher


def test_build_command_all_agents_cli():
    for action, expected_agent in [
        ("run_freehand_cli", "freehand"),
        ("run_goose_cli", "goose"),
        ("run_opencode_cli", "opencode"),
        ("run_openclaw_cli", "openclaw"),
        ("run_dsh_cli", "dsh"),
        ("run_hermes_cli", "hermes"),
    ]:
        env, cmd = launcher.build_command(action)
        assert env["AGENT"] == expected_agent
        assert env["POLICY_PROFILE"] == "default"
        assert "EXPOSE_WEB" not in env
        assert cmd == ["make", "openshell-run"]


def test_build_command_expose_web_and_options():
    env_dsh, cmd_dsh = launcher.build_command("run_dsh_web", use_gpu=True, policy_profile="dev", dry_run=True)
    assert env_dsh == {
        "USE_GPU": "1",
        "DRY_RUN": "1",
        "AGENT": "dsh",
        "POLICY_PROFILE": "dev",
        "EXPOSE_WEB": "1",
    }
    assert cmd_dsh == ["make", "openshell-run"]

    env_oc, cmd_oc = launcher.build_command("run_openclaw_web")
    assert env_oc["AGENT"] == "openclaw"
    assert env_oc["EXPOSE_WEB"] == "1"
    assert cmd_oc == ["make", "openshell-run"]


def test_build_command_management_targets():
    for action, expected_target in [
        ("control", "control"),
        ("build_verified", "build-verified"),
        ("audit_workspace", "audit-workspace"),
        ("openshell_validate", "openshell-validate"),
        ("openshell_verify_e2e", "openshell-verify-e2e"),
        ("test_unit", "test-unit"),
    ]:
        _env, cmd = launcher.build_command(action)
        assert cmd == ["make", expected_target]


def test_build_command_invalid_action_raises():
    with pytest.raises(ValueError):
        launcher.build_command("run_goose_gui")


def test_build_command_with_provider():
    env_local, cmd_local = launcher.build_command("run_freehand_cli", provider="local-openai")
    assert env_local["OPENSHELL_PROVIDER"] == "local-openai"
    assert cmd_local == ["make", "openshell-run"]

    env_none, _ = launcher.build_command("run_freehand_cli", provider="none")
    assert "OPENSHELL_PROVIDER" not in env_none

    env_unset, _ = launcher.build_command("run_freehand_cli", provider=None)
    assert "OPENSHELL_PROVIDER" not in env_unset
