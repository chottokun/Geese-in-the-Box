"""`bin/check-agent-updates.py` のユニットテスト。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

# ハイフン付きファイル名のスクリプトをモジュールとしてロード
SCRIPT_PATH = Path(__file__).resolve().parent.parent / "bin" / "check-agent-updates.py"
SPEC = importlib.util.spec_from_file_location("check_agent_updates", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
check_agent_updates = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_agent_updates)


def _create_mock_repo(tmp_path: Path) -> Path:
    """テスト用の最小リポジトリ構成を一時ディレクトリに生成する。"""
    (tmp_path / "goose").mkdir()
    (tmp_path / "docker").mkdir()

    (tmp_path / "goose" / "Dockerfile").write_text(
        "FROM debian:bookworm-slim\nARG GOOSE_VERSION=1.59.1\n",
        encoding="utf-8",
    )
    (tmp_path / "docker" / "Dockerfile.opencode").write_text(
        "FROM debian:bookworm-slim\nARG OPENCODE_VERSION=2.3.0\n",
        encoding="utf-8",
    )
    (tmp_path / "docker" / "Dockerfile.openclaw").write_text(
        "FROM debian:bookworm-slim\nARG OPENCLAW_VERSION=latest\n",
        encoding="utf-8",
    )
    (tmp_path / "docker" / "Dockerfile.dsh").write_text(
        "FROM node:24-bookworm AS builder\nARG DSH_VERSION=dsh-v0.2.2-rc.3\n",
        encoding="utf-8",
    )
    (tmp_path / "docker" / "Dockerfile.hermes").write_text(
        "FROM debian:bookworm-slim\nARG HERMES_VERSION=main\n",
        encoding="utf-8",
    )
    (tmp_path / "docker-compose.yml").write_text(
        (
            "services:\n"
            "  goose-agent:\n"
            "    build:\n"
            "      args:\n"
            "        GOOSE_VERSION: ${GOOSE_VERSION:-1.59.1}\n"
            "  opencode:\n"
            "    build:\n"
            "      args:\n"
            "        OPENCODE_VERSION: ${OPENCODE_VERSION:-2.3.0}\n"
            "  openclaw:\n"
            "    build:\n"
            "      args:\n"
            "        OPENCLAW_VERSION: ${OPENCLAW_VERSION:-latest}\n"
            "  dsh:\n"
            "    build:\n"
            "      args:\n"
            "        DSH_VERSION: ${DSH_VERSION:-dsh-v0.2.2-rc.3}\n"
            "  hermes:\n"
            "    build:\n"
            "      args:\n"
            "        HERMES_VERSION: ${HERMES_VERSION:-main}\n"
        ),
        encoding="utf-8",
    )
    (tmp_path / ".env.example").write_text(
        (
            "GOOSE_VERSION=1.59.1\n"
            "OPENCODE_VERSION=2.3.0\n"
            "OPENCLAW_VERSION=latest\n"
            "DSH_VERSION=dsh-v0.2.2-rc.3\n"
            "HERMES_VERSION=main\n"
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_get_current_versions_from_repo():
    """実リポジトリから全5エージェントのバージョンが読み取れること。"""
    repo_root = Path(__file__).resolve().parent.parent
    versions = check_agent_updates.get_current_versions(repo_root)
    assert set(versions.keys()) == {"goose", "opencode", "openclaw", "dsh", "hermes"}
    assert all(isinstance(v, str) and len(v) > 0 for v in versions.values())


def test_parse_semver_key_ordering():
    """正式版がプレリリースより上位になり、rc > alpha の順で比較されること。"""
    ordered = sorted(
        ["dsh-v0.2.1", "dsh-v0.2.2-alpha.3", "dsh-v0.2.2-rc.3", "dsh-v0.2.2"],
        key=check_agent_updates._parse_semver_key,
    )
    assert ordered == ["dsh-v0.2.1", "dsh-v0.2.2-alpha.3", "dsh-v0.2.2-rc.3", "dsh-v0.2.2"]


def test_evaluate_updates_rolling_vs_pinned():
    """固定バージョンは更新検知し、ローリングチャネル (latest / main) は更新対象にしないこと。"""
    current = {
        "goose": "1.59.1",
        "opencode": "2.3.0",
        "openclaw": "latest",
        "dsh": "dsh-v0.2.2-rc.3",
        "hermes": "main",
    }
    upstream = {
        "goose": {"latest": "1.60.0"},
        "opencode": {"latest": "2.3.0"},
        "openclaw": {"latest": "2026.11.5"},
        "dsh": {"latest": "dsh-v0.2.2"},
        "hermes": {"latest": "v2026.9.25", "head_sha": "abcdef12"},
    }
    eval_res = check_agent_updates.evaluate_updates(current, upstream)
    assert eval_res["goose"]["update_available"] is True
    assert eval_res["opencode"]["update_available"] is False
    assert eval_res["openclaw"]["update_available"] is False
    assert eval_res["openclaw"]["mode"] == "rolling"
    assert eval_res["dsh"]["update_available"] is True
    assert eval_res["hermes"]["update_available"] is False
    assert eval_res["hermes"]["mode"] == "rolling"


def test_evaluate_updates_when_openclaw_and_hermes_are_pinned():
    """openclaw や hermes がバージョン固定されている場合は更新を検知すること。"""
    current = {
        "goose": "1.59.1",
        "opencode": "2.3.0",
        "openclaw": "2026.11.3",
        "dsh": "dsh-v0.2.2-rc.3",
        "hermes": "v2026.9.21",
    }
    upstream = {
        "goose": {"latest": "1.59.1"},
        "opencode": {"latest": "2.3.0"},
        "openclaw": {"latest": "2026.11.4"},
        "dsh": {"latest": "dsh-v0.2.2-rc.3"},
        "hermes": {"latest": "v2026.9.24", "head_sha": "12345678"},
    }
    eval_res = check_agent_updates.evaluate_updates(current, upstream)
    assert eval_res["openclaw"]["update_available"] is True
    assert eval_res["hermes"]["update_available"] is True


def test_apply_updates_rewrites_files_in_tmp_repo(tmp_path: Path):
    """`apply_updates` が対象ファイルだけを更新し、非対象ファイルを変えないこと。"""
    repo = _create_mock_repo(tmp_path)
    current = check_agent_updates.get_current_versions(repo)
    upstream = {
        "goose": {"latest": "1.60.0"},
        "opencode": {"latest": "2.3.0"},
        "openclaw": {"latest": "2026.11.5"},
        "dsh": {"latest": "dsh-v0.2.2"},
        "hermes": {"latest": "v2026.9.24", "head_sha": "12345678"},
    }
    evaluation = check_agent_updates.evaluate_updates(current, upstream)
    changed = check_agent_updates.apply_updates(repo, evaluation)

    assert set(changed) == {
        "goose/Dockerfile",
        "docker/Dockerfile.dsh",
        "docker-compose.yml",
        ".env.example",
    }
    assert "ARG GOOSE_VERSION=1.60.0" in (repo / "goose" / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG DSH_VERSION=dsh-v0.2.2" in (repo / "docker" / "Dockerfile.dsh").read_text(encoding="utf-8")
    assert "ARG OPENCODE_VERSION=2.3.0" in (repo / "docker" / "Dockerfile.opencode").read_text(encoding="utf-8")
    assert "ARG OPENCLAW_VERSION=latest" in (repo / "docker" / "Dockerfile.openclaw").read_text(encoding="utf-8")
    compose_text = (repo / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${GOOSE_VERSION:-1.60.0}" in compose_text
    assert "${DSH_VERSION:-dsh-v0.2.2}" in compose_text
    env_text = (repo / ".env.example").read_text(encoding="utf-8")
    assert "GOOSE_VERSION=1.60.0" in env_text
    assert "DSH_VERSION=dsh-v0.2.2" in env_text


def test_cli_json_output_with_mocked_upstream(tmp_path: Path, monkeypatch, capsys):
    """CLI `--apply --json` が期待どおりの JSON ペイロードを出力すること。"""
    repo = _create_mock_repo(tmp_path)
    monkeypatch.setattr(
        check_agent_updates,
        "fetch_latest_versions",
        lambda: {
            "goose": {"latest": "1.59.2"},
            "opencode": {"latest": "2.3.0"},
            "openclaw": {"latest": "2026.11.3"},
            "dsh": {"latest": "dsh-v0.2.2-rc.3"},
            "hermes": {"latest": "v2026.9.24", "head_sha": "deadbeef"},
        },
    )

    rc = check_agent_updates.main(["--apply", "--json", "--repo-root", str(repo)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["has_updates"] is True
    assert out["updated_agents"] == ["goose"]
    assert out["updated_services"] == ["goose-agent"]
    assert "goose/Dockerfile" in out["updated_files"]
