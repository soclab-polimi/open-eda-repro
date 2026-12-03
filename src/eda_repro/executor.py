"""Run commands in digest-pinned containers and record what actually ran.

Images are always referenced by digest and run with an explicit `--platform`: with a tag, or
without `--platform`, Docker silently reuses whatever local image matches, whatever its
architecture.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

DOCKER_FALLBACK = Path.home() / ".docker" / "bin" / "docker"  # Docker Desktop, user install


class ExecutorError(RuntimeError):
    pass


@dataclass(frozen=True)
class Mount:
    host: Path
    container: str
    read_only: bool = False


@dataclass(frozen=True)
class ContainerRun:
    returncode: int
    wall_time_s: float
    log: Path
    command: list[str] = field(default_factory=list)


class DockerExecutor:
    def __init__(self, docker: str | Path | None = None):
        fallback = DOCKER_FALLBACK if DOCKER_FALLBACK.exists() else None
        found = docker or shutil.which("docker") or fallback
        if not found:
            raise ExecutorError("docker not found (PATH or ~/.docker/bin)")
        self.docker = str(found)
        # Credential helpers live next to the docker binary and must be on PATH.
        path = f"{Path(self.docker).parent}{os.pathsep}{os.environ.get('PATH', '')}"
        self.env = {**os.environ, "PATH": path}
        # Containers started by run() and still running; stop_all() removes them, e.g. when a
        # campaign is interrupted (killing `docker run` does not stop its container).
        self._lock = threading.Lock()
        self._running: set[str] = set()
        self._stopped: set[str] = set()

    def _docker(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        result = subprocess.run([self.docker, *args], capture_output=True, text=True, env=self.env)
        if check and result.returncode != 0:
            raise ExecutorError(f"docker {' '.join(args[:2])} failed: {result.stderr.strip()}")
        return result

    def info(self) -> dict:
        data = json.loads(self._docker("info", "--format", "{{json .}}").stdout)
        keys = (
            "ServerVersion",
            "OperatingSystem",
            "OSType",
            "Architecture",
            "KernelVersion",
            "NCPU",
            "MemTotal",
            "Driver",
        )
        return {k: data.get(k) for k in keys}

    def pull(self, image: str, platform: str) -> None:
        _require_digest(image)
        self._docker("pull", "--quiet", "--platform", platform, image)

    def image_identity(self, image: str, platform: str) -> dict:
        """The pinned reference plus what Docker resolved it to for `platform`."""
        _require_digest(image)
        data = json.loads(self._docker("image", "inspect", "--platform", platform, image).stdout)[0]
        arch = f"{data.get('Os')}/{data.get('Architecture')}"
        if arch != platform:
            raise ExecutorError(f"{image} resolved to {arch}, expected {platform}")
        descriptor = data.get("Descriptor") or {}
        return {
            "reference": image,
            "platform": platform,
            "image_id": data.get("Id"),  # config digest of the platform image
            "manifest_digest": descriptor.get("digest"),  # platform manifest, when available
            "created": data.get("Created"),
        }

    def run(
        self,
        image: str,
        platform: str,
        command: Sequence[str],
        log: Path,
        mounts: Sequence[Mount] = (),
        env: dict[str, str] | None = None,
        workdir: str | None = None,
        network: str = "none",
        user: str | None = None,
        entrypoint: str | None = None,
        security_opts: Sequence[str] = (),
    ) -> ContainerRun:
        _require_digest(image)
        name = f"eda-repro-{uuid.uuid4().hex[:12]}"
        args = ["run", "--rm", "--name", name, "--platform", platform, "--network", network]
        for m in mounts:
            args += ["-v", f"{m.host.resolve()}:{m.container}{':ro' if m.read_only else ''}"]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        if workdir:
            args += ["-w", workdir]
        if user:
            args += ["--user", user]
        if entrypoint is not None:
            args += ["--entrypoint", entrypoint]
        for opt in security_opts:
            args += ["--security-opt", opt]
        args += [image, *command]

        log.parent.mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        with self._lock:
            self._running.add(name)
        try:
            with open(log, "w") as out:
                result = subprocess.run(
                    [self.docker, *args], stdout=out, stderr=subprocess.STDOUT, env=self.env
                )
        finally:
            with self._lock:
                self._running.discard(name)
                stopped = name in self._stopped
        if stopped:
            raise ExecutorError(f"container {name} was stopped before the command finished")
        return ContainerRun(result.returncode, time.monotonic() - start, log, [self.docker, *args])

    def stop_all(self) -> list[str]:
        """Remove every container started by run() that is still running."""
        with self._lock:
            names = sorted(self._running)
            self._stopped.update(names)
        if names:
            self._docker("rm", "--force", *names, check=False)
        return names


def _require_digest(image: str) -> None:
    if "@sha256:" not in image:
        raise ExecutorError(f"image must be pinned by digest: {image}")
