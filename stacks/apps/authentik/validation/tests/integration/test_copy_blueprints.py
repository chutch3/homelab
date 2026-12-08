"""Exercise the copy script on temporary directories, never shared/live storage."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


APP_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def copy_setup(tmp_path):
    stack = tmp_path / "checkout with spaces"
    source = stack / "blueprints"
    source.mkdir(parents=True)
    (source / "app.yaml").write_text("version: 1\nentries: []\n")
    (source / "README.md").write_text("Not a blueprint\n")
    script = stack / "copy-blueprints.sh"
    shutil.copyfile(APP_ROOT / "copy-blueprints.sh", script)
    destination = tmp_path / "destination with spaces"
    destination.mkdir()
    return script, source, destination


def test_default_is_a_nonmutating_preview(copy_setup):
    result = run_copy(copy_setup)
    assert result.returncode == 0, result.stderr
    assert "Would copy:" in result.stdout
    assert list(copy_setup[2].iterdir()) == []


def test_copy_is_selective_and_idempotent(copy_setup):
    _, source, destination = copy_setup
    orphan = destination / "unmanaged.yaml"
    orphan.write_text("keep me\n")
    result = run_copy(copy_setup, "--apply")
    assert result.returncode == 0, result.stderr
    target = destination / "app.yaml"
    assert target.read_bytes() == (source / "app.yaml").read_bytes()
    assert target.stat().st_mode & 0o777 == 0o644
    assert not (destination / "README.md").exists()
    before = (target.stat().st_ino, target.stat().st_mtime_ns)
    result = run_copy(copy_setup, "--apply")
    assert result.returncode == 0, result.stderr
    assert "Unchanged:" in result.stdout
    assert before == (target.stat().st_ino, target.stat().st_mtime_ns)
    assert orphan.read_text() == "keep me\n"


def test_changed_file_is_replaced(copy_setup):
    _, source, destination = copy_setup
    target = destination / "app.yaml"
    target.write_text("old content\n")
    old_inode = target.stat().st_ino
    result = run_copy(copy_setup, "--apply")
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == (source / "app.yaml").read_bytes()
    assert target.stat().st_ino != old_inode
    assert not list(destination.glob(".blueprint-copy.*"))
    assert not list(destination.glob(".blueprint-refresh.*"))


def test_empty_source_fails_before_any_copy(copy_setup):
    (copy_setup[1] / "z-empty.yaml").touch()
    result = run_copy(copy_setup, "--apply")
    assert result.returncode != 0
    assert "nonempty regular file" in result.stderr
    assert list(copy_setup[2].iterdir()) == []


def test_no_blueprints_fails(copy_setup):
    (copy_setup[1] / "app.yaml").unlink()
    result = run_copy(copy_setup, "--apply")
    assert result.returncode != 0
    assert "No blueprint YAML" in result.stderr
    assert list(copy_setup[2].iterdir()) == []


def test_missing_destination_is_not_created(copy_setup):
    copy_setup[2].rmdir()
    result = run_copy(copy_setup, "--apply")
    assert result.returncode != 0
    assert not copy_setup[2].exists()


def test_destination_symlink_is_rejected(copy_setup, tmp_path):
    outside = tmp_path / "outside.yaml"
    outside.write_text("untouched\n")
    (copy_setup[2] / "app.yaml").symlink_to(outside)
    result = run_copy(copy_setup, "--apply")
    assert result.returncode != 0
    assert "symlink destination" in result.stderr
    assert outside.read_text() == "untouched\n"


def test_failed_copy_preserves_previous_file_and_cleans_staging(copy_setup, tmp_path):
    target = copy_setup[2] / "app.yaml"
    target.write_text("old configuration\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_cp = fake_bin / "cp"
    fake_cp.write_text('#!/bin/bash\nprintf partial > "${@: -1}"\nexit 1\n')
    fake_cp.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    result = run_copy(copy_setup, "--apply", env=env)
    assert result.returncode != 0
    assert target.read_text() == "old configuration\n"
    assert not list(copy_setup[2].glob(".blueprint-copy.*"))


def test_worker_has_read_only_subdirectory_mount():
    compose = yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())
    mounts = [
        mount for mount in compose["services"]["worker"]["volumes"]
        if isinstance(mount, dict) and mount.get("target") == "/blueprints/homelab"
    ]
    assert mounts == [{
        "type": "bind",
        "source": "/mnt/iscsi/app-data/authentik/blueprints",
        "target": "/blueprints/homelab",
        "read_only": True,
    }]
    assert all(
        not isinstance(mount, dict) or not mount.get("target", "").startswith("/blueprints")
        for mount in compose["services"]["proxy"].get("volumes", [])
    )


def run_copy(setup, *args, env=None):
    script, _, destination = setup
    return subprocess.run(
        ["bash", str(script), "--destination", str(destination), *args],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
