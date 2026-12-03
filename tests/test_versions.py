import copy

import pytest

from eda_repro.versions import VersionsError, load_versions, validate_versions


@pytest.fixture
def versions():
    return load_versions()


def test_repository_versions_file_is_valid(versions):
    assert versions["orfs"]["platforms"]


def test_rejects_image_tag(versions):
    bad = copy.deepcopy(versions)
    bad["orfs"]["image"] = "docker.io/openroad/orfs:latest"
    with pytest.raises(VersionsError, match="digest"):
        validate_versions(bad)


def test_rejects_short_commit(versions):
    bad = copy.deepcopy(versions)
    bad["librelane"]["commit"] = "01ddb25"
    with pytest.raises(VersionsError, match="commit"):
        validate_versions(bad)


def test_tools_are_pinned_to_full_commits(versions):
    assert set(versions["tools"]) == {
        "swig",
        "yosys",
        "openroad",
        "opensta",
        "magic",
        "netgen",
        "klayout",
    }


def test_rejects_tool_branch(versions):
    bad = copy.deepcopy(versions)
    bad["tools"]["openroad"]["commit"] = "master"
    with pytest.raises(VersionsError, match="tools.openroad.commit"):
        validate_versions(bad)


def test_orfs_versions_pinned_and_selected():
    from eda_repro.versions import orfs_version

    versions = load_versions()
    assert orfs_version(versions, None) is versions
    alt = orfs_version(versions, "orfs-agent")
    assert alt["orfs"]["name"] == "orfs-agent"
    assert alt["orfs"]["metadata_file"] == "metadata-base.json"
    assert alt["librelane"] == versions["librelane"]
    with pytest.raises(VersionsError):
        orfs_version(versions, "nope")
    bad = copy.deepcopy(versions)
    bad["orfs_versions"]["audopeda"]["image"] = "docker.io/openroad/orfs:latest"
    with pytest.raises(VersionsError):
        validate_versions(bad)
