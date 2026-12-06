import importlib.util
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_validator():
    spec = importlib.util.spec_from_file_location(
        "validate_policy", REPO_ROOT / "openshell" / "validate-policy.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_real_openshell_policies_and_gateway_pass():
    validator = _load_validator()
    for name in ("freehand-default.yaml", "freehand-dev.yaml"):
        errs = validator.validate_policy_file(REPO_ROOT / "openshell" / "policies" / name)
        assert errs == [], f"{name} に検証エラーがあります: {errs}"

    gw_errs = validator.validate_gateway_toml(REPO_ROOT / "openshell" / "gateway.toml.example")
    assert gw_errs == [], f"gateway.toml.example に検証エラーがあります: {gw_errs}"


def test_validator_rejects_wildcard_and_deprecated_inference_local():
    validator = _load_validator()
    bad_policy = {
        "version": 1,
        "filesystem_policy": {"read_write": ["/workspace"]},
        "process": {"run_as_user": "sandboxuser"},
        "network_policies": {
            "bad_wildcard": {
                "endpoints": [{"host": "*.example.com", "port": 443}],
                "binaries": ["/usr/bin/curl"],
            },
            "bad_legacy": {
                "endpoints": [{"host": "inference.local", "port": 443}],
                "binaries": ["/usr/bin/curl"],
            },
        },
    }
    errs = validator.validate_policy_dict(bad_policy)
    assert any("ワイルドカード" in e for e in errs)
    assert any("inference.local" in e for e in errs)


def test_validator_rejects_root_user_and_dangerous_rw_paths():
    validator = _load_validator()
    bad_policy = {
        "version": 1,
        "filesystem_policy": {"read_write": ["/workspace", "/var/run/docker.sock", "/home/user/.ssh"]},
        "process": {"run_as_user": "root"},
        "network_policies": {
            "no_bin": {
                "endpoints": [{"host": "api.openai.com", "port": 443}],
                "binaries": [],
            }
        },
    }
    errs = validator.validate_policy_dict(bad_policy)
    assert any("root" in e for e in errs)
    assert any("docker.sock" in e for e in errs)
    assert any(".ssh" in e for e in errs)
    assert any("binaries" in e for e in errs)


def test_validator_detects_raw_secrets():
    validator = _load_validator()
    errs = validator.check_no_raw_secrets("api_key: sk-1234567890abcdefghijklmnop", "test.yaml")
    assert len(errs) == 1


def test_new_shell_scripts_bash_syntax():
    for rel in (
        "openshell/run-freehand.sh",
        "openshell/run-agent.sh",
        "openshell/verify-e2e.sh",
        "bin/start-freehand-desktop.sh",
        "bin/build-verified-image.sh",
    ):
        path = REPO_ROOT / rel
        assert path.exists(), f"{rel} が見つかりません"
        res = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"{rel} 構文エラー: {res.stderr}"


def _load_renderer():
    spec = importlib.util.spec_from_file_location(
        "render_policy", REPO_ROOT / "openshell" / "render-policy.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_all_dockerfiles_bundle_desktop_common():
    """OpenShell 単体起動時に bind-mount なしで GUI 起動できるよう全6イメージが desktop-common.sh を内包していること"""
    dockerfiles = [
        "goose/Dockerfile",
        "docker/Dockerfile.opencode",
        "docker/Dockerfile.openclaw",
        "docker/Dockerfile.dsh",
        "docker/Dockerfile.hermes",
        "docker/Dockerfile.freehand",
    ]
    for rel in dockerfiles:
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "COPY bin/lib/desktop-common.sh /bin/lib/desktop-common.sh" in text, (
            f"{rel} に desktop-common.sh の COPY が不足しています"
        )


def test_render_all_6_agents_policies_pass_security_validation():
    renderer = _load_renderer()
    assert renderer.main(["--validate-all"]) == 0

    # エージェント固有の RW パスと GUI 最小権限の検証
    dsh_cli = renderer.render_policy("dsh", profile="default", gui=False)
    assert "/opt/dsh/profiles" in dsh_cli["filesystem_policy"]["read_write"]
    assert "/dev/shm" not in dsh_cli["filesystem_policy"]["read_write"]

    dsh_gui = renderer.render_policy("dsh", profile="default", gui=True)
    assert "/dev/shm" in dsh_gui["filesystem_policy"]["read_write"]
    assert "/home/sandboxuser/.cache" in dsh_gui["filesystem_policy"]["read_write"]

    goose_dev = renderer.render_policy("goose", profile="dev", gui=False)
    assert "/home/sandboxuser/.config/goose" in goose_dev["filesystem_policy"]["read_write"]
    assert "github_readonly" in goose_dev["network_policies"]
