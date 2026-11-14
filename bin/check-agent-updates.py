#!/usr/bin/env python3
"""全 AI エージェントの現在バージョンと上流最新バージョンを確認・更新するスクリプト。"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# 各エージェントの上流リポジトリ・設定定義
AGENT_SPECS: dict[str, dict[str, str]] = {
    "goose": {
        "dockerfile": "goose/Dockerfile",
        "arg_name": "GOOSE_VERSION",
        "service": "goose-agent",
        "repo_url": "https://github.com/block/goose.git",
        "rolling_value": "",
    },
    "opencode": {
        "dockerfile": "docker/Dockerfile.opencode",
        "arg_name": "OPENCODE_VERSION",
        "service": "opencode",
        "repo_url": "https://github.com/anomalyco/opencode.git",
        "rolling_value": "",
    },
    "openclaw": {
        "dockerfile": "docker/Dockerfile.openclaw",
        "arg_name": "OPENCLAW_VERSION",
        "service": "openclaw",
        "npm_url": "https://registry.npmjs.org/openclaw/latest",
        "rolling_value": "latest",
    },
    "dsh": {
        "dockerfile": "docker/Dockerfile.dsh",
        "arg_name": "DSH_VERSION",
        "service": "dsh",
        "repo_url": "https://github.com/deepseek-ai/deepseek-harness.git",
        "rolling_value": "",
    },
    "hermes": {
        "dockerfile": "docker/Dockerfile.hermes",
        "arg_name": "HERMES_VERSION",
        "service": "hermes",
        "repo_url": "https://github.com/NousResearch/hermes-agent.git",
        "rolling_value": "main",
    },
}

USER_AGENT = "geese-in-the-box-updater/1.0"


def _run_git_ls_remote(
    repo_url: str,
    *options: str,
    refs: tuple[str, ...] = (),
    timeout: int = 60,
    retries: int = 2,
) -> list[str]:
    """`git ls-remote` を実行し、出力行のリストを返す（一時的な通信遅延時はリトライする）。"""
    cmd = ["git", "ls-remote", *options, repo_url, *refs]
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=timeout)
            return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    assert last_err is not None
    raise last_err


def _check_url_exists(url: str, timeout: int = 15) -> bool:
    """指定 URL にアセットが存在するか（リダイレクト後の HTTP 200 を含む）を確認する。"""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return True
        # 一部の署名付きURLは HEAD を拒否する場合があるため、最小バイトレンジの GET で再確認する
        if exc.code in (403, 405):
            get_req = urllib.request.Request(
                url,
                method="GET",
                headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"},
            )
            try:
                with urllib.request.urlopen(get_req, timeout=timeout) as get_resp:
                    return 200 <= get_resp.status < 400
            except urllib.error.HTTPError:
                return False
        return False
    except urllib.error.URLError:
        return False


def _fetch_json(url: str, timeout: int = 15) -> dict[str, Any]:
    """指定 URL から JSON レスポンスを取得してデコードする。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_semver_key(version: str) -> tuple[int, int, int, int, int, int]:
    """バージョン文字列を比較用のタプルに変換する（正式版をプレリリースより上位とみなす）。"""
    cleaned = version.removeprefix("dsh-").removeprefix("v")
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.?(\d+))?$", cleaned)
    if not match:
        return (0, 0, 0, -1, 0, 0)
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pre_label = match.group(4)
    pre_num = int(match.group(5)) if match.group(5) else 0
    if pre_label is None:
        return (major, minor, patch, 1, 0, 0)
    pre_rank = {"alpha": 1, "beta": 2, "rc": 3}.get(pre_label, 0)
    return (major, minor, patch, 0, pre_rank, pre_num)


def _parse_calver_key(tag: str) -> tuple[int, ...]:
    """`v2026.9.24` 等のドット区切りタグを比較用の整数タプルに変換する。"""
    parts = tag.removeprefix("v").split(".")
    return tuple(int(p) for p in parts if p.isdigit())


def get_current_versions(repo_root: Path) -> dict[str, str]:
    """各 Dockerfile から現在設定されているエージェントバージョンを読み取る。"""
    versions: dict[str, str] = {}
    for agent, spec in AGENT_SPECS.items():
        dockerfile_path = repo_root / spec["dockerfile"]
        content = dockerfile_path.read_text(encoding="utf-8")
        pattern = rf"^\s*ARG\s+{re.escape(spec['arg_name'])}=(\S+)"
        match = re.search(pattern, content, flags=re.MULTILINE)
        if not match:
            raise ValueError(f"{spec['dockerfile']} から {spec['arg_name']} を検出できませんでした")
        versions[agent] = match.group(1)
    return versions


def _fetch_latest_goose() -> dict[str, Any]:
    """Goose の最新安定版タグと公式 `.deb` アセットの存在を確認する。"""
    lines = _run_git_ls_remote(AGENT_SPECS["goose"]["repo_url"], "--tags", "--refs")
    candidates: list[str] = []
    for line in lines:
        ref = line.split()[-1]
        match = re.match(r"^refs/tags/v(\d+\.\d+\.\d+)$", ref)
        if match:
            candidates.append(match.group(1))
    candidates.sort(key=_parse_semver_key, reverse=True)

    for ver in candidates[:10]:
        deb_url = f"https://github.com/block/goose/releases/download/v{ver}/goose_{ver}_amd64.deb"
        if _check_url_exists(deb_url):
            return {"latest": ver, "asset_url": deb_url}
    raise RuntimeError("Goose の有効なリリース (.deb) を取得できませんでした")


def _fetch_latest_opencode() -> dict[str, Any]:
    """OpenCode の最新タグと公式 `.deb` アセットの存在を確認する。"""
    lines = _run_git_ls_remote(AGENT_SPECS["opencode"]["repo_url"], "--tags", "--refs")
    candidates: list[str] = []
    for line in lines:
        ref = line.split()[-1]
        match = re.match(r"^refs/tags/v(\d+\.\d+\.\d+)$", ref)
        if match:
            candidates.append(match.group(1))
    candidates.sort(key=_parse_semver_key, reverse=True)

    for ver in candidates[:10]:
        deb_url = f"https://github.com/anomalyco/opencode/releases/download/v{ver}/opencode-desktop-linux-amd64.deb"
        if _check_url_exists(deb_url):
            return {"latest": ver, "asset_url": deb_url}
    raise RuntimeError("OpenCode の有効なリリース (.deb) を取得できませんでした")


def _fetch_latest_openclaw() -> dict[str, Any]:
    """OpenClaw の npm レジストリ最新バージョンを取得する。"""
    data = _fetch_json(AGENT_SPECS["openclaw"]["npm_url"])
    version = data.get("version")
    if not version or not isinstance(version, str):
        raise RuntimeError("npm レジストリから OpenClaw の最新バージョンを取得できませんでした")
    return {"latest": version}


def _fetch_latest_dsh() -> dict[str, Any]:
    """DeepSeek Harness (dsh) の最新タグを取得する。"""
    lines = _run_git_ls_remote(AGENT_SPECS["dsh"]["repo_url"], "--tags", "--refs")
    candidates: list[str] = []
    for line in lines:
        ref = line.split()[-1]
        match = re.match(r"^refs/tags/(dsh-v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.?\d+)?)$", ref)
        if match:
            candidates.append(match.group(1))
    if not candidates:
        raise RuntimeError("DeepSeek Harness (dsh) のタグを取得できませんでした")
    candidates.sort(key=_parse_semver_key, reverse=True)
    return {"latest": candidates[0]}


def _fetch_latest_hermes() -> dict[str, Any]:
    """Hermes Agent の最新タグと `main` ブランチの最新コミット短SHAを取得する。"""
    repo_url = AGENT_SPECS["hermes"]["repo_url"]
    lines = _run_git_ls_remote(repo_url, refs=("refs/tags/*", "refs/heads/main"))
    tags: list[str] = []
    head_sha = ""
    for line in lines:
        sha, ref = line.split()[0], line.split()[-1]
        if ref == "refs/heads/main":
            head_sha = sha[:8]
            continue
        match = re.match(r"^refs/tags/(v\d+(?:\.\d+)+)$", ref)
        if match:
            tags.append(match.group(1))
    if not tags:
        raise RuntimeError("Hermes Agent のタグを取得できませんでした")
    tags.sort(key=_parse_calver_key, reverse=True)
    return {"latest": tags[0], "head_sha": head_sha}


def fetch_latest_versions() -> dict[str, dict[str, Any]]:
    """全エージェントの上流最新バージョン情報を取得する。"""
    return {
        "goose": _fetch_latest_goose(),
        "opencode": _fetch_latest_opencode(),
        "openclaw": _fetch_latest_openclaw(),
        "dsh": _fetch_latest_dsh(),
        "hermes": _fetch_latest_hermes(),
    }


def evaluate_updates(
    current: dict[str, str],
    upstream: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """現在バージョンと上流最新バージョンを比較し、更新要否を判定する。"""
    result: dict[str, dict[str, Any]] = {}
    for agent, spec in AGENT_SPECS.items():
        cur_ver = current[agent]
        up_info = upstream[agent]
        latest_ver = str(up_info["latest"])
        rolling_val = spec["rolling_value"]
        is_rolling = bool(rolling_val and cur_ver == rolling_val)

        if is_rolling:
            update_available = False
        elif agent == "hermes":
            update_available = _parse_calver_key(latest_ver) > _parse_calver_key(cur_ver)
        elif agent == "openclaw":
            update_available = cur_ver != latest_ver
        else:
            update_available = _parse_semver_key(latest_ver) > _parse_semver_key(cur_ver)

        entry: dict[str, Any] = {
            "current": cur_ver,
            "latest": latest_ver,
            "update_available": update_available,
            "mode": "rolling" if is_rolling else "pinned",
            "service": spec["service"],
        }
        if "head_sha" in up_info:
            entry["head_sha"] = up_info["head_sha"]
        if "asset_url" in up_info:
            entry["asset_url"] = up_info["asset_url"]
        result[agent] = entry
    return result


def apply_updates(repo_root: Path, evaluation: dict[str, dict[str, Any]]) -> list[str]:
    """更新対象エージェントのバージョン定義を設定ファイルへ反映し、変更ファイル一覧を返す。"""
    changed_files: list[str] = []

    def _replace_in_file(rel_path: str, pattern: str, replacement: str) -> None:
        target_path = repo_root / rel_path
        if not target_path.exists():
            return
        original = target_path.read_text(encoding="utf-8")
        updated, count = re.subn(pattern, replacement, original, flags=re.MULTILINE)
        if count > 0 and updated != original:
            target_path.write_text(updated, encoding="utf-8")
            if rel_path not in changed_files:
                changed_files.append(rel_path)

    for agent, info in evaluation.items():
        if not info.get("update_available"):
            continue
        spec = AGENT_SPECS[agent]
        arg_name = spec["arg_name"]
        new_ver = str(info["latest"])

        # 1. Dockerfile の ARG <VAR>=<VAL> を置換
        _replace_in_file(
            spec["dockerfile"],
            rf"^(\s*ARG\s+{re.escape(arg_name)}=)\S+",
            rf"\g<1>{new_ver}",
        )

        # 2. docker-compose.yml の ${<VAR>:-<VAL>} を置換
        _replace_in_file(
            "docker-compose.yml",
            rf"(\$\{{{re.escape(arg_name)}:-)[^}}]+(\}})",
            rf"\g<1>{new_ver}\g<2>",
        )

        # 3. .env.example の <VAR>=<VAL> を置換
        _replace_in_file(
            ".env.example",
            rf"^({re.escape(arg_name)}=)\S+",
            rf"\g<1>{new_ver}",
        )

    return changed_files


def _print_human_report(payload: dict[str, Any]) -> None:
    """人間向けのバージョン確認レポートを標準出力へ表示する。"""
    print("=== Geese-in-the-Box エージェント更新チェック ===")
    header = f"{'エージェント':<12} {'現在設定':<20} {'上流最新':<20} {'状態'}"
    print(header)
    print("-" * 74)
    for agent, info in payload["agents"].items():
        extra = f" (main@{info['head_sha']})" if info.get("head_sha") else ""
        if info["update_available"]:
            status = "🔄 更新あり"
        elif info["mode"] == "rolling":
            status = f"🔁 追従チャネル ({info['current']})"
        else:
            status = "✅ 最新"
        print(f"{agent:<12} {info['current']:<20} {info['latest'] + extra:<20} {status}")

    if payload["applied"]:
        if payload["updated_files"]:
            print("\n更新したファイル:")
            for f in payload["updated_files"]:
                print(f"  - {f}")
        else:
            print("\n更新が必要なファイルはありませんでした。")


def main(argv: list[str] | None = None) -> int:
    """CLI エントリポイント。"""
    parser = argparse.ArgumentParser(
        description="各 AI エージェントの上流最新バージョンを確認し、必要に応じて設定ファイルを更新します。"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="更新可能なエージェントの設定（Dockerfile, docker-compose.yml, .env.example）を書き換えます。",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="結果を JSON 形式で標準出力に出力します（CI 用）。",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="リポジトリルートディレクトリのパス。",
    )
    args = parser.parse_args(argv)

    repo_root: Path = args.repo_root.resolve()
    current = get_current_versions(repo_root)
    upstream = fetch_latest_versions()
    evaluation = evaluate_updates(current, upstream)

    updated_agents = [agent for agent, info in evaluation.items() if info["update_available"]]
    updated_files: list[str] = []
    if args.apply and updated_agents:
        updated_files = apply_updates(repo_root, evaluation)

    payload: dict[str, Any] = {
        "has_updates": len(updated_agents) > 0,
        "updated_agents": updated_agents,
        "updated_services": [evaluation[a]["service"] for a in updated_agents],
        "applied": bool(args.apply),
        "updated_files": updated_files,
        "agents": evaluation,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_human_report(payload)

    return 0


if __name__ == "__main__":
    sys.exit(main())
