# SPDX-License-Identifier: Apache-2.0

import errno
import socket
import subprocess
from unittest.mock import MagicMock

import pytest
from scripts import doctor


@pytest.fixture
def local_checks(monkeypatch):
    outputs = {
        ("docker", "--version"): "Docker version 27.3.0",
        ("docker", "version", "--format", "{{json .Server}}"): '{"Version": "27.3.0"}',
        ("docker", "compose", "version", "--short"): "2.29.7",
        ("uv", "--version"): "uv 0.5.0",
        ("make", "--version"): "GNU Make 4.3\nCopyright",
    }
    for variable, _, _ in doctor.PORTS:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.platform, "release", lambda: "6.6.87.2-microsoft-standard-WSL2")

    def run(args, **kwargs):
        assert kwargs == {"capture_output": True, "text": True, "check": True, "timeout": 5}
        result = outputs[args]
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result)

    listener = MagicMock()
    listener.__enter__.return_value = listener
    monkeypatch.setattr(doctor.subprocess, "run", run)
    monkeypatch.setattr(doctor.socket, "socket", MagicMock(return_value=listener))
    return outputs, listener


@pytest.mark.parametrize("compose", ["v2.29.7", "5.7.0"])
def test_healthy_demo_checks_all_ports(local_checks, capsys, compose):
    outputs, listener = local_checks
    outputs[("docker", "compose", "version", "--short")] = compose

    assert doctor.main() == 0

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 13
    assert all(line.startswith("✓ ") for line in lines[:-1])
    assert lines[-1] == "0 problems found."
    assert [call.args[0] for call in listener.bind.call_args_list] == [
        (host, port)
        for port in (8000, 8026, 1026, 5442, 5443, 3307)
        for host in ("0.0.0.0", "::")  # noqa: S104 - the socket is mocked
    ]
    assert listener.__exit__.call_count == 12


def test_reports_each_failure_with_a_fix(local_checks, monkeypatch, capsys):
    outputs, listener = local_checks
    outputs[("docker", "version", "--format", "{{json .Server}}")] = "null"
    outputs[("docker", "compose", "version", "--short")] = "1.29.2"
    outputs[("uv", "--version")] = FileNotFoundError()
    outputs[("make", "--version")] = subprocess.TimeoutExpired("make", 5)
    monkeypatch.setattr(doctor.platform, "release", lambda: "4.4.0-22621-Microsoft")
    monkeypatch.setenv("OTHOR_APP_PORT", "8181")
    monkeypatch.setenv("OTHOR_MAILPIT_PORT", "bad")
    monkeypatch.setenv("OTHOR_SMTP_PORT", "8181")

    def bind(address):
        if address == ("::", 8181):
            raise OSError(errno.EADDRINUSE, "already in use")

    listener.bind.side_effect = bind

    assert doctor.main() == 1

    lines = capsys.readouterr().out.splitlines()
    failures = [line for line in lines if line.startswith("✗ ")]
    for message in (
        "wsl --set-version <distro> 2",
        "Settings › Resources › WSL integration",
        "https://docs.docker.com/compose/install/",
        "https://docs.astral.sh/uv/getting-started/installation/",
        "sudo apt install make",
        "OTHOR_APP_PORT=8080 make demo",
        "OTHOR_MAILPIT_PORT=8126 make demo",
        "OTHOR_SMTP_PORT=1126 make demo",
    ):
        assert any(message in line for line in failures)
    assert lines[-1] == "8 problems found."


def test_missing_docker_does_not_prevent_other_checks(local_checks, capsys):
    outputs, _ = local_checks
    outputs[("docker", "--version")] = FileNotFoundError()
    del outputs[("docker", "version", "--format", "{{json .Server}}")]
    del outputs[("docker", "compose", "version", "--short")]

    assert doctor.main() == 1

    output = capsys.readouterr().out
    assert "✗ Docker not found" in output
    assert "✓ Port 3307" in output


def test_ports_work_without_ipv6(local_checks, monkeypatch, capsys):
    _, listener = local_checks

    def open_socket(family, unused_kind):
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, "IPv6 unavailable")
        return listener

    monkeypatch.setattr(doctor.socket, "socket", open_socket)

    assert doctor.main() == 0
    assert "0 problems found." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("system", "release", "passed"),
    [("Linux", "6.12.1", True), ("Darwin", "25.1.0", True), ("Windows", "11", False)],
)
def test_native_platforms(local_checks, system, release, passed):
    assert doctor.check_platform(system, release)[0] is passed
