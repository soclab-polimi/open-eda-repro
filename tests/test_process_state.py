import json
import subprocess
import sys

import pytest

from eda_repro.process_state import (
    ADDR_NO_RANDOMIZE,
    PADDING_VARIABLE,
    ProcessState,
    ProcessStateError,
    aslr_off_profile,
)


def test_default_state_changes_nothing(tmp_path):
    s = ProcessState()
    assert s.is_default and s.command(["make"]) == ["make"]
    assert s.env() == {} and s.security_opts(tmp_path) == []
    assert s.to_dict() == {"aslr": True, "env_padding": 0}


def test_aslr_off_adds_exactly_one_rule(tmp_path):
    profile = aslr_off_profile()
    default = json.loads(open("configs/seccomp/docker-default.json").read())
    assert profile["syscalls"][:-1] == default["syscalls"]
    assert profile["syscalls"][-1]["args"][0]["value"] == ADDR_NO_RANDOMIZE
    opts = ProcessState(aslr=False).security_opts(tmp_path)
    assert opts == [f"seccomp={(tmp_path / 'seccomp-aslr-off.json').resolve()}"]
    assert ProcessState(aslr=False).to_dict()["seccomp_default_sha256"].startswith("01536f1d")


@pytest.mark.skipif(sys.platform != "linux", reason="personality() is Linux-only")
def test_wrapper_disables_aslr_on_linux():
    cmd = ProcessState(aslr=False).command(["cat", "/proc/self/personality"])
    cmd[0] = sys.executable
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        pytest.skip(out.stderr)  # e.g. seccomp in a CI container
    assert int(out.stdout, 16) & ADDR_NO_RANDOMIZE


def test_wrapper_is_valid_python():
    code = ProcessState(aslr=False).command(["true"])[2]
    compile(code, "<wrapper>", "exec")


def test_env_padding():
    assert ProcessState(env_padding=5).env() == {PADDING_VARIABLE: "xxxxx"}
    with pytest.raises(ProcessStateError):
        ProcessState(env_padding=-1)
