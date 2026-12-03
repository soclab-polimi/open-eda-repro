import threading
import time

import pytest

from eda_repro.executor import DockerExecutor, ExecutorError

IMAGE = "example.org/img@sha256:" + "0" * 64


def test_stopped_container_raises_and_is_removed(tmp_path):
    docker = tmp_path / "docker"
    calls = tmp_path / "calls"
    # fake docker: `run` sleeps until `rm` creates the stop marker, `rm` records its arguments
    docker.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> {calls}\n'
        f'if [ "$1" = rm ]; then touch {tmp_path}/stop; exit 0; fi\n'
        f"while [ ! -e {tmp_path}/stop ]; do sleep 0.05; done\n"
        "exit 137\n"
    )
    docker.chmod(0o755)
    ex = DockerExecutor(docker)
    errors = []

    def run():
        try:
            ex.run(IMAGE, "linux/amd64", ["true"], log=tmp_path / "log")
        except ExecutorError as e:
            errors.append(e)

    t = threading.Thread(target=run)
    t.start()
    for _ in range(100):
        if ex._running:
            break
        time.sleep(0.02)
    names = ex.stop_all()
    t.join(5)
    assert len(names) == 1 and names[0].startswith("eda-repro-")
    assert errors and "stopped" in str(errors[0])
    assert f"rm --force {names[0]}" in calls.read_text()
    assert f"--name {names[0]}" in calls.read_text()


def test_requires_digest(tmp_path):
    ex = DockerExecutor(tmp_path / "docker")
    with pytest.raises(ExecutorError):
        ex.run("example.org/img:latest", "linux/amd64", ["true"], log=tmp_path / "log")
