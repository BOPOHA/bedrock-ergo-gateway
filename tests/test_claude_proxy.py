import http.server
import threading

import pytest

from bedrock_ergo_gateway.claude_proxy import (
    DEFAULT_LITELLM_VERSION,
    gateway_command,
    litellm_command,
    packaged_litellm_config,
    render_litellm_config,
    wait_until_healthy,
)


class RunningProcess:
    def poll(self):
        return None


class ExitedProcess:
    def poll(self):
        return 1


class HealthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def health_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_port
    server.shutdown()
    server.server_close()
    thread.join()


def test_packaged_litellm_config_exists():
    config = packaged_litellm_config()
    assert config.is_file()
    assert "{{BEDROCK_MODEL}}" in config.read_text()


def test_gateway_command_uses_current_interpreter():
    command = gateway_command("127.0.0.1", 8001, "INFO")
    assert command[1:4] == ["-m", "bedrock_ergo_gateway", "--host"]
    assert "8001" in command
    assert command[-2:] == ["--log-level", "INFO"]
    assert command[command.index("--model") + 1] == "global.amazon.ergo-1.0"


def test_gateway_command_passes_selected_model():
    command = gateway_command("127.0.0.1", 8001, "INFO", "example.custom-model-1")
    assert command[command.index("--model") + 1] == "example.custom-model-1"


def test_litellm_command_pins_version():
    command = litellm_command(
        "/usr/bin/uv",
        packaged_litellm_config(),
        "127.0.0.1",
        8000,
        DEFAULT_LITELLM_VERSION,
    )
    assert command[0] == "/usr/bin/uv"
    assert f"litellm[proxy]=={DEFAULT_LITELLM_VERSION}" in command
    assert "--config" in command
    assert command[-2:] == ["--port", "8000"]


def test_wait_until_healthy_detects_running_server(health_server):
    assert wait_until_healthy("127.0.0.1", health_server, RunningProcess(), timeout=2)


def test_wait_until_healthy_returns_false_when_process_exited():
    assert not wait_until_healthy("127.0.0.1", 1, ExitedProcess(), timeout=0.1)


def test_render_litellm_config_follows_gateway_port(tmp_path):
    template = tmp_path / "litellm.yaml"
    template.write_text("api_base: http://127.0.0.1:8001/v1\n")
    rendered = render_litellm_config(template, "127.0.0.1", 9001)
    try:
        assert "http://127.0.0.1:9001/v1" in rendered.read_text()
    finally:
        rendered.unlink()


def test_render_litellm_config_leaves_custom_url_untouched(tmp_path):
    template = tmp_path / "litellm.yaml"
    template.write_text("api_base: http://127.0.0.1:9999/v1\n")
    rendered = render_litellm_config(template, "127.0.0.1", 9001)
    try:
        assert "http://127.0.0.1:9999/v1" in rendered.read_text()
    finally:
        rendered.unlink()


def test_render_litellm_config_substitutes_model(tmp_path):
    template = tmp_path / "litellm.yaml"
    template.write_text("model_name: {{BEDROCK_MODEL}}\nmodel: openai/{{BEDROCK_MODEL}}\n")
    rendered = render_litellm_config(template, "127.0.0.1", 8001, "example.custom-model-1")
    try:
        text = rendered.read_text()
        assert "model_name: example.custom-model-1" in text
        assert "model: openai/example.custom-model-1" in text
        assert "{{" not in text
    finally:
        rendered.unlink()


def test_render_litellm_config_defaults_to_global_profile(tmp_path):
    template = tmp_path / "litellm.yaml"
    template.write_text("model_name: {{BEDROCK_MODEL}}\n")
    rendered = render_litellm_config(template, "127.0.0.1", 8001)
    try:
        assert "model_name: global.amazon.ergo-1.0" in rendered.read_text()
    finally:
        rendered.unlink()


def test_render_litellm_config_leaves_custom_model_untouched(tmp_path):
    template = tmp_path / "litellm.yaml"
    template.write_text("model_name: my-model\n")
    rendered = render_litellm_config(template, "127.0.0.1", 8001, "example.custom-model-1")
    try:
        assert "model_name: my-model" in rendered.read_text()
    finally:
        rendered.unlink()
