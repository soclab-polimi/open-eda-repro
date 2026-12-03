"""Native ORFS build at the pinned commit (E1 level L3, Linux server only).

The tools are built with ORFS's own recipe at `orfs.commit` (`build_openroad.sh --local`), from
the submodules pinned by that commit, which are the sources of the pinned image: OpenROAD with
Bazel (`--config=release`, hermetic LLVM toolchain), Yosys and kepler-formal with CMake and the
host compiler. System dependencies come from ORFS's `setup.sh`, which needs root: the user runs
it. The build is recorded in `build-info.json` (submodule commits, compilers, binary hashes,
shared libraries) next to the install.

Two steps keep the OpenROAD build local and pinned (found 2026-10-28):

- OpenROAD's `.bazelrc` reads prebuilt actions from the project's remote cache. The build writes
  `tools/OpenROAD/user.bazelrc` (git-ignored, imported by that `.bazelrc`) to turn the remote
  and disk caches off, so every action is compiled on this host.
- Bazel fetches some sources as GitHub archives checked against a pinned sha256. GitHub
  regenerates these archives, and an archive whose repository uses `export-subst` changes when
  the abbreviated hashes it contains get longer (slang: `.git_archival.txt`). Such archives are
  rebuilt from the pinned commit (`git archive` with the original abbreviation + `gzip -n -6`,
  checked against the pinned sha256) into Bazel's repository cache before the build.

    eda-repro build-native fetch      # clone + verify commits, print the sudo step
    sudo tools/src/orfs/<commit12>/setup.sh
    eda-repro build-native build --threads 16
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import signal
import subprocess
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ORFS_REPO = "https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git"
DEFAULT_SRC_ROOT = Path("tools/src/orfs")
# Submodules whose commit must equal the standalone pins in versions.yaml (`tools:`).
PINNED_SUBMODULES = {"tools/OpenROAD": "openroad", "tools/yosys": "yosys"}
BINARIES = ("OpenROAD/bin/openroad", "yosys/bin/yosys", "kepler-formal/bin/kepler-formal")
BAZEL_USER_RC = (
    "# eda-reproducibility native build (E1 L3): build everything locally.\n"
    "build --remote_cache=\n"
    "build --disk_cache=\n"
)
BAZEL_REPOSITORY_CACHE = Path("~/.cache/bazel-repository-cache")  # OpenROAD's .bazelrc
# GitHub archives whose current download no longer matches the pinned sha256, and how to
# rebuild the original (`git -c core.abbrev=<abbrev> archive <commit> | gzip -n -6`).
REBUILT_ARCHIVES = (
    {
        "url": "https://github.com/MikePopoloski/slang/archive/"
        "f04e81565793c768b747a8fd058f3e7aeceee1b5.tar.gz",
        "repo": "https://github.com/MikePopoloski/slang.git",
        "commit": "f04e81565793c768b747a8fd058f3e7aeceee1b5",
        "prefix": "slang-f04e81565793c768b747a8fd058f3e7aeceee1b5/",
        "abbrev": 9,
        "sha256": "ed21154a6eae279e99045c8fa0a7ae2e1e9ca572d3975ef1f22a811a89a8b8b0",
    },
)


class NativeBuildError(RuntimeError):
    pass


def _git(src: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise NativeBuildError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    # rstrip only: a leading space is the state column of `git submodule status`.
    return result.stdout.rstrip()


def source_dir(versions: dict[str, Any], root: Path = DEFAULT_SRC_ROOT) -> Path:
    return root / versions["orfs"]["commit"][:12]


def install_dir(versions: dict[str, Any], root: Path = DEFAULT_SRC_ROOT) -> Path:
    return source_dir(versions, root) / "tools" / "install"


def submodule_commits(src: Path) -> dict[str, str]:
    """Recursive submodule commits; refuses uninitialized or modified submodules."""
    commits = {}
    for line in _git(src, "submodule", "status", "--recursive").splitlines():
        state, rest = line[0], line[1:]
        commit, path = rest.split()[:2]
        if state in "-+U":
            raise NativeBuildError(f"submodule {path} is not at the pinned commit ({state})")
        commits[path] = commit
    return commits


def verify(src: Path, versions: dict[str, Any]) -> dict[str, str]:
    head = _git(src, "rev-parse", "HEAD")
    if head != versions["orfs"]["commit"]:
        raise NativeBuildError(f"{src} is at {head}, expected {versions['orfs']['commit']}")
    if _git(src, "status", "--porcelain", "--ignore-submodules=untracked", "--untracked-files=no"):
        raise NativeBuildError(f"{src} has local changes")
    commits = submodule_commits(src)
    for path, tool in PINNED_SUBMODULES.items():
        expected = versions["tools"][tool]["commit"]
        if commits.get(path) != expected:
            raise NativeBuildError(f"{path} at {commits.get(path)}, versions.yaml pins {expected}")
    return commits


def fetch(versions: dict[str, Any], root: Path = DEFAULT_SRC_ROOT) -> Path:
    """Clone ORFS at the pinned commit with all submodules (idempotent) and verify it."""
    src = source_dir(versions, root)
    commit = versions["orfs"]["commit"]
    if not src.exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--no-checkout", ORFS_REPO, str(src)], check=True)
        subprocess.run(["git", "-C", str(src), "checkout", "--detach", commit], check=True)
    subprocess.run(
        ["git", "-C", str(src), "submodule", "update", "--init", "--recursive"], check=True
    )
    verify(src, versions)
    return src


def _first_line(cmd: list[str], cwd: Path | None = None) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    except FileNotFoundError:
        return None
    text = (out.stdout or out.stderr).strip()
    return text.splitlines()[0] if text else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rebuild_archive(archive: dict[str, Any], cache: Path) -> Path:
    """Put the original GitHub archive into Bazel's repository cache (content-addressed by
    sha256, with the `id-` file of its URL); refuses a rebuild with a different hash."""
    entry = cache.expanduser() / "content_addressable" / "sha256" / archive["sha256"]
    target = entry / "file"
    if not (target.exists() and _sha256(target) == archive["sha256"]):
        with tempfile.TemporaryDirectory() as tmp:
            repo, out = Path(tmp) / "repo.git", Path(tmp) / "archive.tar.gz"
            subprocess.run(
                ["git", "clone", "-q", "--bare", "--filter=blob:none", archive["repo"], str(repo)],
                check=True,
            )
            tar = subprocess.Popen(
                [
                    "git", "-C", str(repo), "-c", f"core.abbrev={archive['abbrev']}", "archive",
                    "--format=tar", f"--prefix={archive['prefix']}", archive["commit"],
                ],
                stdout=subprocess.PIPE,
            )  # fmt: skip
            with out.open("wb") as f:
                gz = subprocess.run(["gzip", "-n", "-6"], stdin=tar.stdout, stdout=f)
            tar.stdout.close()
            if tar.wait() or gz.returncode:
                raise NativeBuildError(f"could not rebuild {archive['url']}")
            if _sha256(out) != archive["sha256"]:
                raise NativeBuildError(f"rebuilt {archive['url']} does not match its sha256")
            entry.mkdir(parents=True, exist_ok=True)
            out.replace(target)
    url_id = hashlib.sha256(archive["url"].encode()).hexdigest()
    (entry / f"id-{url_id}").touch()
    return target


def build_info(src: Path, versions: dict[str, Any], threads: int) -> dict[str, Any]:
    install = src / "tools" / "install"
    binaries = {}
    for rel in BINARIES:
        path = install / rel
        if not path.exists():
            raise NativeBuildError(f"missing after build: {path}")
        comment = subprocess.run(
            ["readelf", "-p", ".comment", str(path)], capture_output=True, text=True
        ).stdout
        ldd = subprocess.run(["ldd", str(path)], capture_output=True, text=True).stdout
        binaries[rel] = {
            "sha256": _sha256(path),
            "compiler": [ln.split("]", 1)[1].strip() for ln in comment.splitlines() if "]" in ln],
            "shared_libraries": sorted(
                ln.split()[0] for ln in ldd.splitlines() if ln.strip() and "=>" in ln
            ),
        }
    return {
        "orfs_commit": versions["orfs"]["commit"],
        "submodules": submodule_commits(src),
        "built": datetime.now(UTC).isoformat(),
        "threads": threads,
        "host": {
            "os": _first_line(["sh", "-c", ". /etc/os-release && echo $PRETTY_NAME"]),
            "kernel": platform.release(),
            "machine": platform.machine(),
        },
        "compilers": {
            "gcc": _first_line(["gcc", "--version"]),
            "clang": _first_line(["clang", "--version"]),
            "cmake": _first_line(["cmake", "--version"]),
            # In OpenROAD's directory: bazelisk picks the version of its .bazelversion.
            "bazel": _first_line(["bazelisk", "--version"], src / "tools" / "OpenROAD")
            or _first_line(["bazel", "--version"], src / "tools" / "OpenROAD"),
        },
        "klayout": _first_line(["klayout", "-v"]),
        "bazel_user_rc": BAZEL_USER_RC,
        "rebuilt_archives": list(REBUILT_ARCHIVES),
        "binaries": binaries,
    }


def build(versions: dict[str, Any], threads: int, root: Path = DEFAULT_SRC_ROOT) -> Path:
    """Build with ORFS's recipe into <src>/tools/install; write build-info.json there."""
    if platform.system() != "Linux":
        raise NativeBuildError("the native build is for the Linux server only")
    src = source_dir(versions, root)
    if not src.exists():
        raise NativeBuildError(f"{src} missing: run `eda-repro build-native fetch` first")
    verify(src, versions)
    (src / "tools" / "OpenROAD" / "user.bazelrc").write_text(BAZEL_USER_RC)
    for archive in REBUILT_ARCHIVES:
        rebuild_archive(archive, BAZEL_REPOSITORY_CACHE)
    log = src / "build-native.log"
    with log.open("w") as out:
        result = subprocess.run(
            ["./build_openroad.sh", "--local", "--no_init", "--threads", str(threads)],
            cwd=src,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    if result.returncode != 0:
        raise NativeBuildError(f"build failed (exit {result.returncode}), see {log}")
    verify(src, versions)  # the build must not have moved any submodule
    info = build_info(src, versions, threads)
    path = install_dir(versions, root) / "build-info.json"
    path.write_text(json.dumps(info, indent=2))
    return path


class NativeExecutor:
    """Runs a flow command on the host instead of in the image (same interface as
    DockerExecutor.run): container paths in the command, environment and working directory are
    mapped to host paths, ORFS's root to the native checkout, and the environment is minimal
    (PATH, HOME, LANG unset) plus the trial's variables, as in the container."""

    def __init__(self, versions: dict[str, Any], root: Path = DEFAULT_SRC_ROOT):
        from eda_repro.flows.orfs import ORFS_ROOT

        self.versions = versions
        self.src = source_dir(versions, root).resolve()
        self.info_path = install_dir(versions, root).resolve() / "build-info.json"
        if not self.info_path.exists():
            raise NativeBuildError(f"no native build ({self.info_path}): run build-native build")
        self.orfs_root = ORFS_ROOT
        self._lock = threading.Lock()
        self._running: dict[int, subprocess.Popen] = {}
        self._stopped: set[int] = set()

    def info(self) -> dict[str, Any]:
        return {
            "native": True,
            "OperatingSystem": _first_line(["sh", "-c", ". /etc/os-release && echo $PRETTY_NAME"]),
            "KernelVersion": platform.release(),
            "Architecture": platform.machine(),
        }

    def image_identity(self, image: str, platform_: str) -> dict[str, Any]:
        """What ran instead of the image: the native build and its binary hashes."""
        info = json.loads(self.info_path.read_text())
        verify(self.src, self.versions)
        for rel, b in info["binaries"].items():
            if _sha256(self.src / "tools" / "install" / rel) != b["sha256"]:
                raise NativeBuildError(f"{rel} changed since the build was recorded")
        return {"native_build": str(self.src), "replaces_image": image, **info}

    def _mapper(self, mounts) -> Any:
        pairs = sorted(
            [(m.container, str(m.host.resolve())) for m in mounts]
            + [(self.orfs_root, str(self.src))],
            key=lambda p: -len(p[0]),
        )
        pattern = re.compile("|".join(re.escape(c) + r"(?=/|\b|$)" for c, _ in pairs))
        table = dict(pairs)
        return lambda text: pattern.sub(lambda m: table[m.group(0)], text)

    def run(
        self,
        image,
        platform_,
        command,
        log,
        mounts=(),
        env=None,
        workdir=None,
        network="none",
        user=None,
        entrypoint=None,
        security_opts=(),
    ):
        from eda_repro.executor import ContainerRun, ExecutorError

        mapped = self._mapper(mounts)
        cmd = [mapped(c) for c in command]
        run_env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp"}
        run_env.update({k: mapped(v) for k, v in (env or {}).items()})
        cwd = mapped(workdir) if workdir else None
        log.parent.mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        with open(log, "w") as out:
            proc = subprocess.Popen(
                cmd,
                stdout=out,
                stderr=subprocess.STDOUT,
                env=run_env,
                cwd=cwd,
                start_new_session=True,
            )
            with self._lock:
                self._running[proc.pid] = proc
            try:
                returncode = proc.wait()
            finally:
                with self._lock:
                    self._running.pop(proc.pid, None)
                    stopped = proc.pid in self._stopped
        if stopped:
            raise ExecutorError(f"native process {proc.pid} was stopped before it finished")
        return ContainerRun(returncode, time.monotonic() - start, log, ["native", *cmd])

    def stop_all(self) -> list[str]:
        with self._lock:
            procs = list(self._running.values())
            self._stopped.update(p.pid for p in procs)
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return [str(p.pid) for p in procs]
