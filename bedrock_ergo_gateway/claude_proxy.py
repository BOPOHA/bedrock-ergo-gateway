"""Run the Claude Code translation proxy and the signed Bedrock gateway.

The launcher starts the local SigV4 gateway, waits until it is healthy, and
then starts LiteLLM as an Anthropic-compatible translation layer for Claude
Code. Both processes are supervised and terminated together.
"""

from __future__ import annotations

import argparse
import http.client
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bedrock_ergo_gateway import __version__
from bedrock_ergo_gateway.gateway import DEFAULT_MODEL

LOG = logging.getLogger("bedrock_ergo_gateway.claude_proxy")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_GATEWAY_PORT = 8001
DEFAULT_PROXY_PORT = 8000
DEFAULT_LITELLM_VERSION = "1.112.0"
DEFAULT_GATEWAY_URL = "http://127.0.0.1:8001/v1"
MODEL_PLACEHOLDER = "{{BEDROCK_MODEL}}"
STARTUP_TIMEOUT = 30.0
SHUTDOWN_TIMEOUT = 10.0


def packaged_litellm_config() -> Path:
    """Return the path to the LiteLLM configuration shipped with the package."""

    return Path(__file__).resolve().with_name("litellm.yaml")


def connect_host(host: str) -> str:
    """Return an address a local client can use to reach a bound host."""

    if host in {"0.0.0.0", "::"}:
        return "127.0.0.1"
    return host


def render_litellm_config(
    template: Path,
    gateway_host: str,
    gateway_port: int,
    model: str = DEFAULT_MODEL,
) -> Path:
    """Render the LiteLLM config with the selected gateway address and model.

    The packaged configuration points at the default gateway URL. When the
    gateway port is changed, substitute that URL so LiteLLM follows it. Custom
    configurations that use a different URL are left untouched.

    The template names the model with the ``{{BEDROCK_MODEL}}`` placeholder,
    which is replaced with the selected model ID (``BEDROCK_MODEL`` or
    ``--model``). Configurations without the placeholder are left untouched.
    """

    local_host = connect_host(gateway_host)
    if ":" in local_host and not local_host.startswith("["):
        local_host = f"[{local_host}]"
    gateway_url = f"http://{local_host}:{gateway_port}/v1"

    rendered = (
        template.read_text(encoding="utf-8").replace(DEFAULT_GATEWAY_URL, gateway_url).replace(MODEL_PLACEHOLDER, model)
    )
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="bedrock-ergo-litellm-",
        suffix=".yaml",
        delete=False,
    ) as config_file:
        config_file.write(rendered)
    return Path(config_file.name)


def gateway_command(host: str, port: int, log_level: str, model: str = DEFAULT_MODEL) -> list[str]:
    return [
        sys.executable,
        "-m",
        "bedrock_ergo_gateway",
        "--host",
        host,
        "--port",
        str(port),
        "--model",
        model,
        "--log-level",
        log_level,
    ]


def litellm_command(
    uv_executable: str,
    config: Path,
    host: str,
    port: int,
    version: str,
) -> list[str]:
    return [
        uv_executable,
        "tool",
        "run",
        "--from",
        f"litellm[proxy]=={version}",
        "litellm",
        "--config",
        str(config),
        "--host",
        host,
        "--port",
        str(port),
    ]


def wait_until_healthy(host: str, port: int, process: subprocess.Popen, timeout: float) -> bool:
    """Poll the gateway health endpoint until it answers or the process exits."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        connection = http.client.HTTPConnection(host, port, timeout=1)
        try:
            connection.request("GET", "/healthz")
            response = connection.getresponse()
            response.read()
            if response.status == 200:
                return True
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(0.1)
    return False


def start_process(command: list[str]) -> subprocess.Popen:
    """Start a child in its own process group on POSIX systems."""

    options: dict = {}
    if os.name == "posix":
        options["start_new_session"] = True
    return subprocess.Popen(command, **options)


def signal_process(process: subprocess.Popen, sig: int) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(process.pid), sig)
        else:
            process.send_signal(sig)
    except (ProcessLookupError, PermissionError):
        pass


def stop_processes(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        signal_process(process, signal.SIGTERM)

    for process in processes:
        if process.poll() is not None:
            continue
        try:
            process.wait(timeout=SHUTDOWN_TIMEOUT)
        except subprocess.TimeoutExpired:
            signal_process(process, signal.SIGKILL)
            process.wait()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bedrock-ergo-claude",
        description="Run the signed Bedrock gateway and the Claude Code translation proxy.",
    )
    parser.add_argument("--host", default=os.environ.get("GATEWAY_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--gateway-port",
        type=int,
        default=int(os.environ.get("BEDROCK_GATEWAY_PORT", str(DEFAULT_GATEWAY_PORT))),
    )
    parser.add_argument(
        "--proxy-port",
        type=int,
        default=int(os.environ.get("LITELLM_PORT", str(DEFAULT_PROXY_PORT))),
    )
    parser.add_argument(
        "--litellm-version",
        default=os.environ.get("LITELLM_VERSION", DEFAULT_LITELLM_VERSION),
        help="LiteLLM version to run through uv (default: %(default)s)",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("BEDROCK_MODEL") or DEFAULT_MODEL,
        help="Bedrock model or inference profile ID (default: %(default)s)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=packaged_litellm_config(),
        help="LiteLLM configuration file (default: packaged litellm.yaml)",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO").upper(),
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    uv_executable = shutil.which("uv")
    if uv_executable is None:
        LOG.error("uv is required to run LiteLLM. Install it from https://docs.astral.sh/uv/")
        return 1
    if not args.config.is_file():
        LOG.error("LiteLLM configuration not found: %s", args.config)
        return 1
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        LOG.warning(
            "Binding to %s exposes an unauthenticated gateway to the network",
            args.host,
        )

    try:
        litellm_config = render_litellm_config(args.config, args.host, args.gateway_port, args.model)
    except OSError as exc:
        LOG.error("Unable to render LiteLLM configuration: %s", exc)
        return 1

    processes: list[subprocess.Popen] = []

    def request_shutdown(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    try:
        try:
            gateway = start_process(gateway_command(args.host, args.gateway_port, args.log_level, args.model))
        except OSError as exc:
            LOG.error("Unable to start the Bedrock gateway: %s", exc)
            return 1
        processes.append(gateway)
        LOG.info("Starting Bedrock gateway on %s:%d", args.host, args.gateway_port)

        if not wait_until_healthy(connect_host(args.host), args.gateway_port, gateway, STARTUP_TIMEOUT):
            if gateway.poll() is None:
                LOG.error("Bedrock gateway did not become healthy within %.0fs", STARTUP_TIMEOUT)
            else:
                LOG.error("Bedrock gateway exited during startup with status %s", gateway.returncode)
            return 1

        try:
            proxy = start_process(
                litellm_command(
                    uv_executable,
                    litellm_config,
                    args.host,
                    args.proxy_port,
                    args.litellm_version,
                )
            )
        except OSError as exc:
            LOG.error("Unable to start LiteLLM: %s", exc)
            return 1
        processes.append(proxy)
        LOG.info(
            "Starting Claude Code proxy on http://%s:%d (LiteLLM %s)",
            args.host,
            args.proxy_port,
            args.litellm_version,
        )

        while True:
            for process in processes:
                status = process.poll()
                if status is not None:
                    LOG.error("Child process %s exited with status %s", process.args[0], status)
                    return status if status else 1
            time.sleep(0.2)
    except KeyboardInterrupt:
        LOG.info("Shutting down")
        return 0
    finally:
        stop_processes(processes)
        litellm_config.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
