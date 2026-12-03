import subprocess
from pathlib import Path

import pytest

from eda_repro.tools import install
from eda_repro.versions import load_versions


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setattr(install.subprocess, "run", lambda cmd, **kw: recorded.append(cmd))
    return recorded


def test_install_prefix_is_per_commit():
    assert install.install_prefix("yosys", "a5af9d690a43744bf6b2cc3dea2717c16b54621c") == Path(
        "tools/install/yosys/a5af9d690a43"
    )


def test_install_passes_pinned_commit(calls, tmp_path):
    versions = load_versions()
    install.install_tools(versions, ["yosys"], install_root=tmp_path)
    assert calls[0][-1] == "prereqs"
    _, _, action, tool, repo, commit, prefix = calls[1]
    assert (action, tool, commit) == ("build", "yosys", versions["tools"]["yosys"]["commit"])
    assert prefix == str((tmp_path / "yosys" / commit[:12]).resolve())


def test_install_rejects_unpinned_tool(calls):
    with pytest.raises(KeyError, match="verilator"):
        install.install_tools(load_versions(), ["verilator"])
    assert calls == []


def test_script_rejects_moving_ref():
    result = subprocess.run(
        ["bash", "scripts/install_tools.sh", "build", "yosys", "url", "master", "/tmp/x"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "full 40-char SHA" in result.stdout
