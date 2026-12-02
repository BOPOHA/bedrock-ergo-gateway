import http.client
import json
import socket
import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest
from botocore.credentials import Credentials

from bedrock_ergo_gateway import __version__
from bedrock_ergo_gateway.gateway import (
    DEFAULT_MODEL,
    MAX_BODY,
    GatewayConfig,
    make_handler,
)

ENDPOINT = "https://bedrock-runtime.us-west-2.amazonaws.com"
DEFAULT_CREDENTIALS = Credentials("access", "secret", "session-token")


class Session:
    def __init__(self, credentials=DEFAULT_CREDENTIALS):
        self.credentials = credentials

    def get_credentials(self):
        return self.credentials


@pytest.fixture
def gateway_factory():
    resources = []

    def start(upstream, credentials=DEFAULT_CREDENTIALS, model=DEFAULT_MODEL, max_body=MAX_BODY):
        transport = httpx.MockTransport(upstream)
        client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(10),
            follow_redirects=False,
            trust_env=False,
        )
        config = GatewayConfig(
            region="us-west-2",
            endpoint=ENDPOINT,
            model=model,
            max_body=max_body,
        )
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(Session(credentials), config, client),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        resources.append((connection, server, thread, client))
        return connection

    yield start

    for connection, server, thread, client in resources:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join()
        client.close()


def request(connection, method, path, body=None, headers=None):
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    return response, response.read()


def test_healthz(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    response, body = request(connection, "GET", "/healthz")
    assert response.status == 200
    assert json.loads(body) == {"status": "ok"}


def test_models_uses_configured_model(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500), model="us.amazon.ergo-1.0")
    response, body = request(connection, "GET", "/v1/models")
    assert response.status == 200
    assert json.loads(body)["data"][0]["id"] == "us.amazon.ergo-1.0"


def test_unknown_route_returns_json_404(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    response, body = request(connection, "POST", "/v1/unknown", body=b"")
    assert response.status == 404
    assert json.loads(body)["error"]["type"] == "gateway_error"


def test_signed_stream_and_tool_body(gateway_factory):
    seen = []

    def upstream(request):
        seen.append(request)
        return httpx.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                "x-amzn-requestid": "request-123",
                "x-internal-header": "drop-me",
            },
            stream=httpx.ByteStream(b"data: one\n\ndata: [DONE]\n\n"),
        )

    connection = gateway_factory(upstream)
    payload = b'{"model":"global.amazon.ergo-1.0","stream":true,"tools":[{"type":"function"}]}'
    response, body = request(
        connection,
        "POST",
        "/v1/responses?include=reasoning",
        body=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer local-placeholder",
            "X-Custom-Header": "drop-me-too",
        },
    )

    assert response.status == 200
    assert body == b"data: one\n\ndata: [DONE]\n\n"
    assert response.getheader("content-type") == "text/event-stream"
    assert response.getheader("x-amzn-requestid") == "request-123"
    assert response.getheader("x-internal-header") is None
    assert response.getheader("connection") == "close"

    upstream_request = seen[0]
    assert str(upstream_request.url) == f"{ENDPOINT}/openai/v1/responses?include=reasoning"
    assert upstream_request.content == payload
    assert "Credential=access/" in upstream_request.headers["authorization"]
    assert "/us-west-2/bedrock/aws4_request" in upstream_request.headers["authorization"]
    assert upstream_request.headers["x-amz-security-token"] == "session-token"
    assert upstream_request.headers["accept-encoding"] == "identity"
    assert "x-custom-header" not in upstream_request.headers


def test_content_length_is_forwarded(gateway_factory):
    def upstream(request):
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "content-length": "11"},
            stream=httpx.ByteStream(b'{"ok":true}'),
        )

    connection = gateway_factory(upstream)
    response, body = request(connection, "POST", "/v1/chat/completions", body=b"{}")
    assert response.status == 200
    assert body == b'{"ok":true}'
    assert response.getheader("content-length") == str(len(body))
    assert response.getheader("connection") != "close"


def test_upstream_error_is_forwarded(gateway_factory):
    def upstream(request):
        return httpx.Response(
            403,
            headers={
                "content-type": "application/json",
                "content-length": "18",
                "retry-after": "7",
            },
            stream=httpx.ByteStream(b'{"error":"denied"}'),
        )

    connection = gateway_factory(upstream)
    response, body = request(connection, "POST", "/v1/chat/completions", body=b"{}")
    assert response.status == 403
    assert body == b'{"error":"denied"}'
    assert response.getheader("retry-after") == "7"


def test_missing_credentials_returns_503(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500), credentials=None)
    response, body = request(connection, "POST", "/v1/responses", body=b"{}")
    assert response.status == 503
    assert json.loads(body)["error"]["type"] == "gateway_error"


def test_upstream_connect_error_returns_502(gateway_factory):
    def upstream(request):
        raise httpx.ConnectError("connection refused", request=request)

    connection = gateway_factory(upstream)
    response, body = request(connection, "POST", "/v1/responses", body=b"{}")
    assert response.status == 502
    assert json.loads(body)["error"]["type"] == "gateway_error"


def test_get_and_delete_response_routes(gateway_factory):
    seen = []

    def upstream(request):
        seen.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "content-length": "2"},
            stream=httpx.ByteStream(b"{}"),
        )

    connection = gateway_factory(upstream)
    response, _ = request(connection, "GET", "/v1/responses/resp_123")
    assert response.status == 200
    response, _ = request(connection, "DELETE", "/v1/responses/resp_123")
    assert response.status == 200
    assert [item.method for item in seen] == ["GET", "DELETE"]
    assert all(item.url.path == "/openai/v1/responses/resp_123" for item in seen)


def test_server_header_identifies_gateway_without_python_version(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    response, _ = request(connection, "GET", "/healthz")
    server_header = response.getheader("server")
    assert server_header == f"bedrock-ergo-gateway/{__version__}"
    assert "Python" not in server_header


def raw_request(port, payload):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(payload)
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def test_rejects_transfer_encoding(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    port = connection.port
    response = raw_request(
        port,
        b"POST /v1/responses HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    )
    assert response.startswith(b"HTTP/1.1 400 ")


def test_rejects_invalid_content_length(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    port = connection.port
    response = raw_request(
        port,
        b"POST /v1/responses HTTP/1.1\r\nHost: localhost\r\nContent-Length: nope\r\n\r\n",
    )
    assert response.startswith(b"HTTP/1.1 400 ")


def test_rejects_duplicate_content_length(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500))
    port = connection.port
    response = raw_request(
        port,
        b"POST /v1/responses HTTP/1.1\r\nHost: localhost\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}",
    )
    assert response.startswith(b"HTTP/1.1 400 ")


def test_rejects_oversized_body(gateway_factory):
    connection = gateway_factory(lambda request: httpx.Response(500), max_body=8)
    port = connection.port
    response = raw_request(
        port,
        b"POST /v1/responses HTTP/1.1\r\nHost: localhost\r\nContent-Length: 9\r\n\r\n123456789",
    )
    assert response.startswith(b"HTTP/1.1 400 ")
