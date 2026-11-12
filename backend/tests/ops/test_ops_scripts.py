"""Lifecycle and refresh commands run only against dry runs or local command doubles."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def run_script(name, tmp_path, **env):
    return subprocess.run(
        ["bash", str(ROOT / "ops" / name)],
        env={**os.environ, "SFFWIKI_OPS_CONFIG": str(tmp_path / "absent"), **env},
        text=True,
        capture_output=True,
        timeout=15,
    )


@pytest.mark.parametrize(
    "script", ["startup-prep.sh", "install-server-tuning.sh", "apply-cache-tuning.sh"]
)
def test_full_profile_keeps_mcp_and_does_not_enable_registration(script, tmp_path):
    result = run_script(
        script, tmp_path, SFFWIKI_DRY_RUN="1", SFFWIKI_PROFILE="full", AUTO_APPROVAL_ENABLED="false"
    )
    assert result.returncode == 0, result.stderr
    assert "up -d redis api plugin" in result.stdout
    assert "registration_worker" not in result.stdout
    assert "restart=no" not in result.stdout
    assert " stop " not in result.stdout


def test_startup_only_starts_registration_when_explicitly_enabled(tmp_path):
    result = run_script(
        "startup-prep.sh", tmp_path, SFFWIKI_DRY_RUN="1", AUTO_APPROVAL_ENABLED="true"
    )
    assert result.returncode == 0
    assert "up -d redis api plugin registration_worker beat" in result.stdout


def test_wiki_only_startup_excludes_ai(tmp_path):
    result = run_script(
        "startup-prep.sh", tmp_path, SFFWIKI_DRY_RUN="1", SFFWIKI_PROFILE="wiki-only"
    )
    assert result.returncode == 0
    assert "api plugin" not in result.stdout
    assert "filter_api" not in result.stdout


@pytest.mark.parametrize("filter_project", [None, "existing_filter_project"])
@pytest.mark.parametrize("filter_directory", [None, "/srv/separate-filter-release"])
def test_full_startup_uses_independent_filter_compose_project(
    tmp_path, filter_project, filter_directory
):
    environment = {
        "SFFWIKI_DRY_RUN": "1",
        "SFFWIKI_PROFILE": "full",
        "AUTO_APPROVAL_ENABLED": "false",
        "COMPOSE_PROJECT_NAME": "existing_ai_project",
    }
    if filter_project:
        environment["FILTER_COMPOSE_PROJECT_NAME"] = filter_project
    if filter_directory:
        environment["FILTER_EXTENSION_DIR"] = filter_directory
    result = run_script("startup-prep.sh", tmp_path, **environment)
    assert result.returncode == 0, result.stderr
    ai = next(line for line in result.stdout.splitlines() if "up -d redis api plugin" in line)
    filtered = next(line for line in result.stdout.splitlines() if "up -d redis filter_api" in line)
    assert "-p existing_ai_project " in ai
    assert f"-p {filter_project or 'wiki_filter_extension'} " in filtered
    assert "existing_ai_project" not in filtered
    expected_directory = filter_directory or "/wiki-filter-extension"
    assert f"{expected_directory}/docker-compose.yml" in filtered
    assert "registration_worker" not in result.stdout


def command(tmp_path, name, body):
    script = tmp_path / name
    script.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body)
    script.chmod(0o700)


def test_full_startup_recovers_stopped_filter_before_readiness(tmp_path):
    started, log = tmp_path / "filter-started", tmp_path / "docker-commands"
    command(tmp_path, "id", "echo 0\n")
    command(
        tmp_path,
        "docker",
        """printf '%s\\n' "$*" >> "$MOCK_DOCKER_LOG"
if [[ "$*" == *'up -d redis filter_api'* ]]; then : > "$MOCK_FILTER_STARTED"; fi
if [[ "$1" == inspect ]]; then
  [[ "$*" != *filter_extension_* || -f "$MOCK_FILTER_STARTED" ]] || exit 1
  echo true
fi
if [[ "$*" == 'exec opensearch curl '* ]]; then
  printf '%s' '{"status":"yellow","timed_out":false}'
fi
""",
    )
    command(tmp_path, "curl", "printf '%s' '{\"ready\":true}'\n")
    command(tmp_path, "logger", "exit 0\n")
    result = run_script(
        "startup-prep.sh",
        tmp_path,
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        SFFWIKI_PROFILE="full",
        AUTO_APPROVAL_ENABLED="false",
        MOCK_DOCKER_LOG=str(log),
        MOCK_FILTER_STARTED=str(started),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert started.is_file()
    commands = log.read_text()
    assert commands.index("up -d redis filter_api") < commands.index("filter_extension_redis")


def test_missing_required_service_fails_health_but_wiki_only_excludes_ai(tmp_path):
    command(
        tmp_path,
        "docker",
        """[[ "$*" != *ai_extension_plugin* ]] || exit 1
if [[ "$1" == inspect ]]; then echo true; fi
if [[ "$*" == 'exec opensearch curl '* ]]; then
  printf '%s' '{"status":"green","timed_out":false}'
fi
""",
    )
    command(tmp_path, "curl", "printf '%s' '{\"ready\":true}'\n")
    command(tmp_path, "logger", "exit 0\n")
    path = str(tmp_path) + os.pathsep + os.environ["PATH"]
    result = run_script("health-check.sh", tmp_path, PATH=path, SFFWIKI_PROFILE="full")
    assert result.returncode != 0
    assert "ai_extension_plugin" in result.stderr
    assert (
        run_script("health-check.sh", tmp_path, PATH=path, SFFWIKI_PROFILE="wiki-only").returncode
        == 0
    )


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize(
    "payload,http_exit,ready",
    [
        ('{"status":"green","timed_out":false}', "0", True),
        ('{"status":"yellow","timed_out":false}', "0", True),
        ('{"status":"red","timed_out":false}', "0", False),
        ('{"status":"green","timed_out":true}', "0", False),
        ('{"status":"green"}', "0", False),
        ("invalid json", "0", False),
        ('{"status":"green","timed_out":false}', "22", False),
    ],
)
def test_opensearch_health_uses_internal_port_and_validates_json(
    tmp_path, override, payload, http_exit, ready
):
    log = tmp_path / "probes"
    command(
        tmp_path,
        "docker",
        """printf 'docker %s\\n' "$*" >> "$MOCK_PROBE_LOG"
if [[ "$1" == inspect ]]; then echo true
elif [[ "$*" == 'exec opensearch curl '* ]]; then
  printf '%s' "$MOCK_OPENSEARCH_JSON"
  exit "$MOCK_OPENSEARCH_EXIT"
else exit 1
fi
""",
    )
    command(
        tmp_path,
        "curl",
        """printf 'curl %s\\n' "$*" >> "$MOCK_PROBE_LOG"
if [[ "$*" == *'/_cluster/health'* ]]; then
  printf '%s' "$MOCK_OPENSEARCH_JSON"
  exit "$MOCK_OPENSEARCH_EXIT"
fi
""",
    )
    command(tmp_path, "logger", "exit 0\n")
    environment = {
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "SFFWIKI_PROFILE": "wiki-only",
        "MOCK_PROBE_LOG": str(log),
        "MOCK_OPENSEARCH_JSON": payload,
        "MOCK_OPENSEARCH_EXIT": http_exit,
        "LOCAL_OPENSEARCH_URL": "http://override.test:9201/_cluster/health" if override else "",
    }
    result = run_script("health-check.sh", tmp_path, **environment)
    assert (result.returncode == 0) == ready, result.stdout + result.stderr
    probes = log.read_text()
    if override:
        assert "docker exec opensearch curl" not in probes
        assert "override.test:9201/_cluster/health" in probes
    else:
        assert "docker exec opensearch curl" in probes
        assert not any("9200" in line for line in probes.splitlines() if line.startswith("curl "))


@pytest.mark.parametrize("failed", [False, True])
def test_filter_refresh_token_is_private_and_partial_failure_is_nonzero(tmp_path, failed):
    log = tmp_path / "argv"
    command(
        tmp_path,
        "curl",
        """printf '%s\\n' "$*" >> "$MOCK_ARGV"
if [[ "$*" == *'/api/refresh'* ]]; then
  while [[ "$1" != --config ]]; do shift; done
  python3 -c 'import os,stat,sys; assert stat.S_IMODE(os.stat(sys.argv[1]).st_mode) == 0o600' "$2"
  grep -q 'Authorization: Bearer private-refresh-token' "$2"
  printf '%s' "$MOCK_RESULT"
fi
""",
    )
    command(tmp_path, "logger", "exit 0\n")
    result = run_script(
        "filter-refresh.sh",
        tmp_path,
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        FILTER_REFRESH_TOKEN="private-refresh-token",
        MOCK_ARGV=str(log),
        MOCK_RESULT='{"refreshed":1,"total":2,"failed":["x"]}'
        if failed
        else '{"refreshed":2,"total":2,"failed":[]}',
    )
    assert (result.returncode != 0) == failed, result.stdout + result.stderr
    assert "private-refresh-token" not in log.read_text() + result.stdout + result.stderr


def test_ops_and_schedules_have_one_canonical_release_path():
    for path in [*(ROOT / "ops").glob("*.sh"), *(ROOT / "backup/scripts").glob("*.sh")]:
        assert '/lib" && pwd)/paths.sh' not in path.read_text()
    for path in [*(ROOT / "ops").glob("*.cron"), *(ROOT / "backup/systemd").glob("*.service")]:
        assert "/home/ubuntu/projects/wiki_ai_extension" not in path.read_text()


@pytest.mark.parametrize(
    "loaded,accepted",
    [
        (
            "{ path=/opt/sffwiki/current/backup/scripts/daily-backup.sh ; argv[]=/opt/sffwiki/current/backup/scripts/daily-backup.sh ; }",
            True,
        ),
        (
            "{ path=/old/release/backup/scripts/daily-backup.sh ; argv[]=/opt/sffwiki/current/backup/scripts/daily-backup.sh ; }",
            False,
        ),
        (
            "{ path=/bin/bash ; argv[]=/bin/bash /opt/sffwiki/current/backup/scripts/daily-backup.sh ; }",
            False,
        ),
        (
            "{ path=/opt/sffwiki/current/backup/scripts/daily-backup.sh ; } { path=/old/release/daily-backup.sh ; }",
            False,
        ),
        ("", False),
        ("malformed private-operator-value", False),
    ],
)
def test_backup_installer_checks_loaded_command_including_dropin_overrides(
    tmp_path, loaded, accepted
):
    command(tmp_path, "systemctl", 'printf "%s" "$MOCK_LOADED_EXEC"\n')
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; ops_verify_service_command daily-backup.service /opt/sffwiki/current/backup/scripts/daily-backup.sh',
            "test",
            str(ROOT / "ops/common.sh"),
        ],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "SFFWIKI_OPS_CONFIG": str(tmp_path / "absent"),
            "MOCK_LOADED_EXEC": loaded,
        },
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert (result.returncode == 0) == accepted, result.stdout + result.stderr
    assert "private-operator-value" not in result.stdout + result.stderr
    if not accepted:
        assert "FragmentPath and DropInPaths" in result.stderr


def test_updating_schedule_preserves_custom_calendar(tmp_path):
    target = tmp_path / "cron"
    target.write_text("17 3 * * 2 root /some/old/release/ops/health-check.sh --custom\n")
    source = ROOT / "ops/sffwiki-health.cron"
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; ops_install_schedule "$2" "$3"',
            "test",
            str(ROOT / "ops/common.sh"),
            str(source),
            str(target),
        ],
        env={
            **os.environ,
            "SFFWIKI_OPS_CONFIG": str(tmp_path / "absent"),
            "SFFWIKI_CURRENT_RELEASE": "/opt/sffwiki/current",
        },
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert (
        target.read_text() == "17 3 * * 2 root /opt/sffwiki/current/ops/health-check.sh --custom\n"
    )


@pytest.mark.parametrize("override", [False, True])
def test_release_install_uses_new_source_when_runtime_configuration_points_to_old_current(
    tmp_path, override
):
    old, new, selected = (
        tmp_path / name for name in ["old-release", "new-release", "selected-release"]
    )
    old.mkdir()
    selected.mkdir()
    (new / "ops").mkdir(parents=True)
    for name in ["common.sh", "install-release-path.sh"]:
        shutil.copyfile(ROOT / "ops" / name, new / "ops" / name)
    current = tmp_path / "current"
    current.symlink_to(old)
    config = tmp_path / "operations.conf"
    config.write_text(f'AI_EXTENSION_DIR="{current}"\nSFFWIKI_CURRENT_RELEASE="{current}"\n')
    command(tmp_path, "id", "echo 0\n")
    environment = {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "SFFWIKI_OPS_CONFIG": str(config),
    }
    environment.pop("SFFWIKI_RELEASE_SOURCE", None)
    if override:
        environment["SFFWIKI_RELEASE_SOURCE"] = str(selected)
    result = subprocess.run(
        ["bash", str(new / "ops/install-release-path.sh")],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert current.is_symlink()
    assert current.resolve(strict=True) == (selected if override else new)
    assert old.is_dir()
    assert not list(tmp_path.glob(".current-*"))


def test_release_install_missing_source_keeps_old_current(tmp_path):
    old = tmp_path / "old-release"
    old.mkdir()
    current = tmp_path / "current"
    current.symlink_to(old)
    command(tmp_path, "id", "echo 0\n")
    result = run_script(
        "install-release-path.sh",
        tmp_path,
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        SFFWIKI_CURRENT_RELEASE=str(current),
        SFFWIKI_RELEASE_SOURCE=str(tmp_path / "missing-release"),
    )
    assert result.returncode != 0
    assert current.resolve(strict=True) == old
    assert not list(tmp_path.glob(".current-*"))
