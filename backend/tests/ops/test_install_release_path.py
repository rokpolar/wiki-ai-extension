"""The release switch moves only the stable link, atomically, and refuses unsafe targets."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def stub_root(tmp_path):
    stub = tmp_path / "id"
    stub.write_text("#!/usr/bin/env bash\necho 0\n")
    stub.chmod(0o700)


def release_with_script(tmp_path, name="new-release"):
    release = tmp_path / name
    (release / "scripts").mkdir(parents=True)
    shutil.copyfile(
        ROOT / "scripts/install-release-path.sh", release / "scripts/install-release-path.sh"
    )
    return release


def run(release, tmp_path, **env):
    stub_root(tmp_path)
    environment = {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
    }
    environment.pop("SFFWIKI_RELEASE_SOURCE", None)
    environment.pop("SFFWIKI_DRY_RUN", None)
    environment.update(env)
    return subprocess.run(
        ["bash", str(release / "scripts/install-release-path.sh")],
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
    )


@pytest.mark.parametrize("override", [False, True])
def test_link_moves_to_script_release_unless_source_is_explicit(tmp_path, override):
    old, selected = tmp_path / "old-release", tmp_path / "selected-release"
    old.mkdir()
    selected.mkdir()
    new = release_with_script(tmp_path)
    current = tmp_path / "current"
    current.symlink_to(old)
    env = {"SFFWIKI_CURRENT_RELEASE": str(current)}
    if override:
        env["SFFWIKI_RELEASE_SOURCE"] = str(selected)
    result = run(new, tmp_path, **env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert current.is_symlink()
    assert current.resolve(strict=True) == (selected if override else new).resolve()
    assert old.is_dir()
    assert not list(tmp_path.glob(".current-*"))


def test_absent_link_is_created(tmp_path):
    new = release_with_script(tmp_path)
    current = tmp_path / "nested" / "current"
    result = run(new, tmp_path, SFFWIKI_CURRENT_RELEASE=str(current))
    assert result.returncode == 0, result.stdout + result.stderr
    assert current.resolve(strict=True) == new.resolve()


def test_missing_source_keeps_old_link(tmp_path):
    old = tmp_path / "old-release"
    old.mkdir()
    new = release_with_script(tmp_path)
    current = tmp_path / "current"
    current.symlink_to(old)
    result = run(
        new,
        tmp_path,
        SFFWIKI_CURRENT_RELEASE=str(current),
        SFFWIKI_RELEASE_SOURCE=str(tmp_path / "missing-release"),
    )
    assert result.returncode != 0
    assert current.resolve(strict=True) == old
    assert not list(tmp_path.glob(".current-*"))


@pytest.mark.parametrize("kind", ["directory", "file"])
def test_non_symlink_target_is_refused(tmp_path, kind):
    new = release_with_script(tmp_path)
    current = tmp_path / "current"
    if kind == "directory":
        current.mkdir()
        (current / "keep").write_text("data")
    else:
        current.write_text("data")
    result = run(new, tmp_path, SFFWIKI_CURRENT_RELEASE=str(current))
    assert result.returncode != 0
    assert "must be a symlink or absent" in result.stdout + result.stderr
    assert not current.is_symlink()
    assert not list(tmp_path.glob(".current-*"))


def test_dry_run_prints_plan_and_changes_nothing(tmp_path):
    old = tmp_path / "old-release"
    old.mkdir()
    new = release_with_script(tmp_path)
    current = tmp_path / "current"
    current.symlink_to(old)
    result = run(new, tmp_path, SFFWIKI_CURRENT_RELEASE=str(current), SFFWIKI_DRY_RUN="1")
    assert result.returncode == 0, result.stderr
    assert f"{current} -> {new.resolve()}" in result.stdout
    assert current.resolve(strict=True) == old


def test_refuses_to_run_as_non_root(tmp_path):
    new = release_with_script(tmp_path)
    current = tmp_path / "current"
    stub = tmp_path / "id"
    stub.write_text("#!/usr/bin/env bash\necho 1000\n")
    stub.chmod(0o700)
    result = subprocess.run(
        ["bash", str(new / "scripts/install-release-path.sh")],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "SFFWIKI_CURRENT_RELEASE": str(current),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert not current.exists() and not current.is_symlink()
