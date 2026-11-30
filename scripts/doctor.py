# SPDX-License-Identifier: Apache-2.0
"""Check local prerequisites for the demo without starting any services."""

import errno
import json
import os
import platform
import re
import socket
import subprocess

PORTS = (
    ("OTHOR_APP_PORT", 8000, 8080),
    ("OTHOR_MAILPIT_PORT", 8026, 8126),
    ("OTHOR_SMTP_PORT", 1026, 1126),
    ("OTHOR_META_DB_PORT", 5442, 5542),
    ("OTHOR_SALES_DW_PORT", 5443, 5543),
    ("OTHOR_ERP_DB_PORT", 3307, 3407),
)


def command(*args: str) -> str:
    try:
        # Run fixed commands without a shell.
        return subprocess.run(  # noqa: S603
            args, capture_output=True, text=True, check=True, timeout=5
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def docker_server_version() -> str:
    output = command("docker", "version", "--format", "{{json .Server}}")
    try:
        server = json.loads(output)
    except ValueError:
        return ""
    if isinstance(server, dict) and isinstance(version := server.get("Version"), str):
        return version
    return ""


def check_platform(system: str, release: str) -> tuple[bool, str]:
    kernel = release.lower()
    if system == "Windows":
        return False, "Windows terminal. Run make doctor and make demo in a WSL 2 terminal."
    if system == "Linux":
        if "wsl2" in kernel or "microsoft-standard" in kernel:
            return True, "Running in WSL 2"
        if "microsoft" in kernel or os.environ.get("WSL_DISTRO_NAME"):
            return False, "WSL 2 kernel not detected. In PowerShell: wsl --set-version <distro> 2"
    return True, f"Running on {system}"


def probe_port(port: int) -> None:
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):  # noqa: S104
        try:
            with socket.socket(family, socket.SOCK_STREAM) as listener:
                if family == socket.AF_INET6:
                    listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                listener.bind((host, port))
        except OSError as error:
            if family != socket.AF_INET6 or error.errno not in {
                errno.EAFNOSUPPORT,
                errno.EPROTONOSUPPORT,
                errno.EADDRNOTAVAIL,
            }:
                raise


def check_port(
    variable: str, default: int, alternative: int, ports_in_use: dict[int, str]
) -> tuple[bool, str]:
    raw = os.environ.get(variable) or str(default)
    if str(alternative) == raw or alternative in ports_in_use:
        alternative = next(
            port for port in range(8080, 65536) if str(port) != raw and port not in ports_in_use
        )
    override = f"{variable}={alternative} make demo"
    fix = f"Set an unused port, for example: {override}"
    if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 65535:
        return False, f"{variable}={raw!r} is not a port between 1 and 65535. {fix}"
    port = int(raw)
    if other := ports_in_use.get(port):
        return False, f"Port {port} ({variable}) is also set by {other}. {fix}"
    ports_in_use[port] = variable
    try:
        probe_port(port)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            return (
                False,
                f"Port {port} ({variable}) is taken. Free it, or set an unused port: {override}",
            )
        return False, f"Could not bind port {port} ({variable}): {error.strerror}. {fix}"
    return True, f"Port {port} ({variable}) is free"


def main() -> int:
    system, release = platform.system(), platform.release()
    docker = command("docker", "--version")
    server = docker_server_version() if docker else ""
    compose = command("docker", "compose", "version", "--short") if docker else ""
    # Compose v5 uses the same CLI and behavior as v2.
    compose_supported = bool(re.fullmatch(r"v?(?:2|5)\.\d+\.\d+(?:[-+].+)?", compose))
    uv = command("uv", "--version")
    make = command("make", "--version").splitlines()
    daemon_fix = "Start the Docker daemon (on systemd Linux: sudo systemctl start docker)."
    if system == "Windows" or "microsoft" in release.lower() or os.environ.get("WSL_DISTRO_NAME"):
        daemon_fix = "Start Docker Desktop and enable Settings › Resources › WSL integration for your distribution."
    elif system == "Darwin":
        daemon_fix = "Start Docker Desktop: open -a Docker"
    checks = [
        check_platform(system, release),
        (
            bool(docker),
            docker
            or "Docker not found. On Windows or macOS, install Docker Desktop. On Linux, follow https://docs.docker.com/get-started/get-docker/",
        ),
        (
            bool(server),
            f"Docker daemon answering (Server {server})"
            if server
            else f"Docker daemon did not answer. {daemon_fix} Check with: docker version",
        ),
        (
            compose_supported,
            f"Compose version {compose or 'unavailable'}"
            + (
                ""
                if compose_supported
                else ". Update Docker Desktop, or with Docker's apt repo configured run: sudo apt install docker-compose-plugin. Other installs: https://docs.docker.com/compose/install/"
            ),
        ),
        (
            bool(uv),
            uv
            or "uv not found. In Linux, WSL or macOS run: curl -LsSf https://astral.sh/uv/install.sh | sh. Other installs: https://docs.astral.sh/uv/getting-started/installation/",
        ),
        (
            bool(make),
            make[0]
            if make
            else "make not found. On Ubuntu: sudo apt install make. On macOS: xcode-select --install.",
        ),
    ]
    ports_in_use: dict[int, str] = {}
    checks.extend(
        check_port(variable, default, alternative, ports_in_use)
        for variable, default, alternative in PORTS
    )
    problems = 0
    for passed, description in checks:
        print(f"{'✓' if passed else '✗'} {description}")
        problems += not passed
    print(f"{problems} {'problem' if problems == 1 else 'problems'} found.")
    return int(problems > 0)


if __name__ == "__main__":
    raise SystemExit(main())
