"""OpenAI-compatible HTTP gateway that signs requests for Amazon Bedrock.

The gateway listens on a local interface, accepts the OpenAI Responses and
Chat Completions routes used by coding agents, signs each request with the
standard AWS credential chain, and streams the Bedrock response back to the
client. It never logs request or response bodies.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import signal
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError, NoCredentialsError, ProfileNotFound

from bedrock_ergo_gateway import __version__

LOG = logging.getLogger("bedrock_ergo_gateway")

DEFAULT_MODEL = "global.amazon.ergo-1.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_SIGNING_NAME = "bedrock"
MAX_BODY = 16 * 1024 * 1024
UPSTREAM_TIMEOUT = httpx.Timeout(600.0, connect=10.0)

ROUTES = {
    "POST": re.compile(r"^/v1/(?:responses(?:/[^/]+/cancel)?|chat/completions)$"),
    "GET": re.compile(r"^/v1/responses/[^/]+$"),
    "DELETE": re.compile(r"^/v1/responses/[^/]+$"),
}

# Request headers that are safe and useful to forward to Bedrock. Everything
# else (including the client's Authorization header) is dropped.
FORWARDED_HEADERS = frozenset(
    {
        "accept",
        "content-type",
        "openai-project",
        "x-amzn-bedrock-guardrailidentifier",
        "x-amzn-bedrock-guardrailversion",
    }
)

# Response headers that are safe to relay. Hop-by-hop headers and headers that
# describe the upstream transfer encoding are deliberately excluded.
RESPONSE_HEADERS = frozenset(
    {
        "content-encoding",
        "content-type",
        "retry-after",
        "x-amz-request-id",
        "x-amzn-bedrock-input-token-count",
        "x-amzn-bedrock-invocation-latency",
        "x-amzn-bedrock-output-token-count",
        "x-amzn-requestid",
    }
)


@dataclass(frozen=True)
class GatewayConfig:
    """Runtime configuration for the gateway."""

    region: str
    endpoint: str
    signing_name: str = DEFAULT_SIGNING_NAME
    model: str = DEFAULT_MODEL
    max_body: int = MAX_BODY


def resolve_endpoint(session: boto3.Session, region: str) -> tuple[str, str]:
    """Resolve the Bedrock Runtime endpoint and signing name via public boto3 APIs.

    Using a real client (instead of ``session._session``) honours custom
    endpoints, FIPS, dual-stack, and partition-specific hostnames.
    """

    client = session.client("bedrock-runtime", region_name=region)
    try:
        endpoint = (client.meta.endpoint_url or "").rstrip("/")
        if not endpoint:
            raise ValueError(f"No Bedrock Runtime endpoint for region {region!r}")
        signing_name = client.meta.service_model.signing_name or DEFAULT_SIGNING_NAME
        return endpoint, signing_name
    finally:
        client.close()


def make_handler(
    session: boto3.Session,
    config: GatewayConfig,
    http_client: httpx.Client,
) -> type[BaseHTTPRequestHandler]:
    """Build a request handler bound to the given AWS session and HTTP client."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"bedrock-ergo-gateway/{__version__}"
        sys_version = ""

        def version_string(self) -> str:
            return self.server_version

        def log_message(self, fmt: str, *args: object) -> None:
            LOG.info("%s - %s", self.address_string(), fmt % args)

        def send_json(self, status: int, payload: dict, *, close: bool = False) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if close:
                self.close_connection = True
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def error_json(self, status: int, message: str) -> None:
            # Error responses may be sent before the request body is consumed,
            # so close the connection instead of trying to reuse it.
            self.send_json(
                status,
                {"error": {"message": message, "type": "gateway_error"}},
                close=True,
            )

        def dispatch(self) -> None:
            try:
                path = urlsplit(self.path)
            except ValueError:
                self.error_json(400, "Invalid request target")
                return

            if self.command == "GET" and path.path == "/healthz":
                self.send_json(200, {"status": "ok"})
                return

            if self.command == "GET" and path.path == "/v1/models":
                self.send_json(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": config.model,
                                "object": "model",
                                "created": 0,
                                "owned_by": "amazon",
                            }
                        ],
                    },
                )
                return

            route = ROUTES.get(self.command)
            if route is None or not route.fullmatch(path.path):
                self.error_json(404, "Route not supported")
                return

            if self.headers.get("Transfer-Encoding"):
                self.error_json(400, "Transfer-Encoding is not supported")
                return

            content_lengths = self.headers.get_all("Content-Length", [])
            if len(content_lengths) > 1:
                self.error_json(400, "Multiple Content-Length headers are not supported")
                return
            try:
                length = int(content_lengths[0]) if content_lengths else 0
                if length < 0 or length > config.max_body:
                    raise ValueError
            except ValueError:
                self.error_json(400, "Invalid Content-Length")
                return

            try:
                body = self.rfile.read(length)
            except OSError:
                self.error_json(400, "Unable to read request body")
                return
            if len(body) != length:
                self.error_json(400, "Incomplete request body")
                return

            self.proxy(path.path, path.query, body)

        def proxy(self, path: str, query: str, body: bytes) -> None:
            url = f"{config.endpoint}/openai{path}"
            if query:
                url = f"{url}?{query}"

            headers = {key: value for key, value in self.headers.items() if key.lower() in FORWARDED_HEADERS}
            headers["Accept-Encoding"] = "identity"

            try:
                credentials = session.get_credentials()
                if credentials is None:
                    self.error_json(503, "AWS credentials are not available")
                    return

                request = AWSRequest(method=self.command, url=url, data=body, headers=headers)
                signer = SigV4Auth(credentials.get_frozen_credentials(), config.signing_name, config.region)
                signer.add_auth(request)

                with http_client.stream(
                    self.command,
                    url,
                    headers=dict(request.headers),
                    content=body,
                ) as response:
                    self.send_response(response.status_code)
                    for key, value in response.headers.items():
                        if key.lower() in RESPONSE_HEADERS:
                            self.send_header(key, value)

                    content_length = response.headers.get("content-length")
                    if content_length is not None:
                        self.send_header("Content-Length", content_length)
                    else:
                        # Streaming responses have no length. HTTP/1.1 requires
                        # either a length or chunked encoding, so close the
                        # connection to delimit the body.
                        self.close_connection = True
                        self.send_header("Connection", "close")

                    self.end_headers()
                    for chunk in response.iter_raw():
                        self.wfile.write(chunk)
                        self.wfile.flush()
            except NoCredentialsError:
                self.error_json(503, "AWS credentials are not available")
            except (BotoCoreError, httpx.HTTPError) as exc:
                LOG.error("Upstream request failed: %s", exc)
                if not getattr(self, "_response_started", False):
                    self.error_json(502, "AWS request failed; see gateway logs")
                else:
                    self.close_connection = True
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except Exception:
                LOG.exception("Unexpected gateway error")
                if not getattr(self, "_response_started", False):
                    self.error_json(500, "Internal gateway error")
                else:
                    self.close_connection = True

        def send_response(self, code: int, message: str | None = None) -> None:
            self._response_started = True
            super().send_response(code, message)

        do_GET = dispatch
        do_POST = dispatch
        do_DELETE = dispatch

    return Handler


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bedrock-ergo-gateway",
        description="Serve the Amazon Bedrock OpenAI API with AWS credentials.",
    )
    parser.add_argument("--host", default=os.environ.get("GATEWAY_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("GATEWAY_PORT", str(DEFAULT_PORT))),
    )
    parser.add_argument("--region", default=os.environ.get("AWS_REGION"))
    parser.add_argument("--model", default=os.environ.get("BEDROCK_MODEL") or DEFAULT_MODEL)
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

    try:
        session = boto3.Session()
    except ProfileNotFound as exc:
        parser.error(str(exc))

    region = args.region or session.region_name
    if not region:
        parser.error("Set AWS_REGION or configure a region in your AWS profile")

    try:
        endpoint, signing_name = resolve_endpoint(session, region)
    except (BotoCoreError, ValueError) as exc:
        parser.error(f"Unable to resolve the Bedrock Runtime endpoint: {exc}")

    config = GatewayConfig(
        region=region,
        endpoint=endpoint,
        signing_name=signing_name,
        model=args.model,
    )
    http_client = httpx.Client(
        timeout=UPSTREAM_TIMEOUT,
        follow_redirects=False,
        trust_env=False,
    )
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(session, config, http_client),
    )
    server.daemon_threads = True

    def request_shutdown(signum: int, frame: object) -> None:
        LOG.info("Received signal %s, shutting down", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    LOG.info(
        "Serving %s on http://%s:%d (Bedrock region %s)",
        config.model,
        args.host,
        args.port,
        config.region,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        http_client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
