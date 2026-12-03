import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from eda_repro import native
from eda_repro.executor import ExecutorError, Mount


def make_executor(tmp_path):
    ex = object.__new__(native.NativeExecutor)
    ex.versions = {}
    ex.src = tmp_path / "orfs"
    ex.info_path = tmp_path / "build-info.json"
    ex.orfs_root = "/OpenROAD-flow-scripts"
    ex._lock = threading.Lock()
    ex._running = {}
    ex._stopped = set()
    return ex


def test_paths_are_mapped(tmp_path):
    ex = make_executor(tmp_path)
    work = tmp_path / "w"
    work.mkdir()
    mapped = ex._mapper([Mount(work, "/work"), Mount(tmp_path, "/inputs", read_only=True)])
    text = "source /OpenROAD-flow-scripts/env.sh; make WORK_HOME=/work X=/inputs/a.v /workspace"
    out = mapped(text)
    assert f"{tmp_path / 'orfs'}/env.sh" in out
    assert f"WORK_HOME={work.resolve()}" in out and f"X={tmp_path.resolve()}/a.v" in out
    assert out.endswith(" /workspace")  # not a mount


def test_run_maps_command_env_and_cwd(tmp_path):
    ex = make_executor(tmp_path)
    work = tmp_path / "w"
    work.mkdir()
    run = ex.run(
        "img",
        "linux/amd64",
        ["sh", "-c", 'pwd; echo "$OUT"; echo "$LANG"'],
        log=tmp_path / "log",
        mounts=[Mount(work, "/work")],
        env={"OUT": "/work/x"},
        workdir="/work",
    )
    lines = (tmp_path / "log").read_text().splitlines()
    assert run.returncode == 0 and run.command[0] == "native"
    assert Path(lines[0]).resolve() == work.resolve()
    assert lines[1] == f"{work.resolve()}/x" and lines[2] == ""


def test_stop_all_kills_and_raises(tmp_path):
    ex = make_executor(tmp_path)
    errors = []

    def run():
        try:
            ex.run("img", "p", ["sleep", "30"], log=tmp_path / "log")
        except ExecutorError as e:
            errors.append(e)

    t = threading.Thread(target=run)
    t.start()
    for _ in range(100):
        if ex._running:
            break
        time.sleep(0.02)
    assert len(ex.stop_all()) == 1
    t.join(5)
    assert errors and "stopped" in str(errors[0])


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def test_verify_checks_head_and_pins(tmp_path, monkeypatch):
    src = tmp_path / "orfs"
    src.mkdir()
    git(src, "init", "-q")
    git(
        src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"
    )
    head = subprocess.run(
        ["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    versions = {
        "orfs": {"commit": head},
        "tools": {"openroad": {"commit": "a" * 40}, "yosys": {"commit": "b" * 40}},
    }
    commits = {"tools/OpenROAD": "a" * 40, "tools/yosys": "b" * 40}
    monkeypatch.setattr(native, "submodule_commits", lambda s: dict(commits))
    assert native.verify(src, versions) == commits
    commits["tools/yosys"] = "c" * 40
    with pytest.raises(native.NativeBuildError, match="tools/yosys"):
        native.verify(src, versions)
    with pytest.raises(native.NativeBuildError, match="expected"):
        native.verify(src, {**versions, "orfs": {"commit": "d" * 40}})


def test_native_only_for_orfs(tmp_path):
    from eda_repro import campaign as camp

    spec = tmp_path / "s.yaml"
    spec.write_text(
        "campaign: x\ngroups: [{condition: a, flow: librelane, executor: native,"
        " cases: {sky130: [gcd]}}]"
    )
    with pytest.raises(camp.CampaignError):
        camp.load_spec(spec)


def test_submodule_commits_keeps_state_column(monkeypatch, tmp_path):
    # The first line starts with a space (state column): it must not be stripped away.
    out = f" {'c' * 40} tools/OpenROAD (v1)\n {'b' * 40} tools/yosys (v2)\n"
    monkeypatch.setattr(
        native.subprocess,
        "run",
        lambda *a, **k: native.subprocess.CompletedProcess(a, 0, stdout=out, stderr=""),
    )
    assert native.submodule_commits(tmp_path) == {
        "tools/OpenROAD": "c" * 40,
        "tools/yosys": "b" * 40,
    }


def test_rebuild_archive(tmp_path):
    # A local repository stands in for GitHub: the rebuilt archive must match its sha256.
    repo = tmp_path / "src"
    repo.mkdir()
    env = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    (repo / ".gitattributes").write_text(".git_archival.txt export-subst\n")
    (repo / ".git_archival.txt").write_text("node: $Format:%H$\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True, env={**os.environ, **env})
    commit = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    tar = subprocess.run(
        [*git, "archive", "--format=tar", "--prefix=p/", commit], capture_output=True, check=True
    ).stdout
    expected = native.hashlib.sha256(
        subprocess.run(["gzip", "-n", "-6"], input=tar, capture_output=True, check=True).stdout
    ).hexdigest()
    archive = {
        "url": "https://example.org/a.tar.gz",
        "repo": str(repo),
        "commit": commit,
        "prefix": "p/",
        "abbrev": 9,
        "sha256": expected,
    }
    path = native.rebuild_archive(archive, tmp_path / "cache")
    assert path == tmp_path / "cache/content_addressable/sha256" / expected / "file"
    url_id = native.hashlib.sha256(archive["url"].encode()).hexdigest()
    assert (path.parent / f"id-{url_id}").exists()
    with pytest.raises(native.NativeBuildError, match="does not match"):
        native.rebuild_archive({**archive, "sha256": "0" * 64}, tmp_path / "cache2")
