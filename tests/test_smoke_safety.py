"""Issue #1: test tooling must refuse an API outside its own contour."""
import os
import subprocess

import pytest


def test_smoke_refuses_foreign_api_before_docker(tmp_path):
    # Given a live API override and a Docker sentinel, when smoke starts,
    # then it refuses before any infrastructure or API operation.
    sentinel = tmp_path / "docker_called"
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\ntouch "{sentinel}"\nexit 91\n')
    docker.chmod(0o755)
    result = subprocess.run(
        ["bash", "scripts/smoke.sh"],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
             "BASE": "http://localhost:8080", "TEST_PORT": "18080"},
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "REFUSAL" in result.stderr
    assert not sentinel.exists()


def test_smoke_compose_disables_external_llm():
    # Given external LLM settings, when the smoke contour is resolved,
    # then neither service receives permission or credentials.
    import json
    try:
        compose = subprocess.run(["docker", "compose", "version"], capture_output=True)
    except FileNotFoundError:
        pytest.skip("Docker CLI is not installed")
    if compose.returncode:
        pytest.skip("Docker Compose is unavailable")
    result = subprocess.run(
        ["docker", "compose", "-f", "compose.yaml", "-f", "compose.smoke.yaml",
         "config", "--format", "json"], capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    services = json.loads(result.stdout)["services"]
    for service in ("app", "worker"):
        env = services[service]["environment"]
        assert env["LLM_MODE"] == "manual"
        assert env["ALLOW_EXTERNAL_LLM"] == "false"
        assert env["LLM_API_KEY"] == ""
