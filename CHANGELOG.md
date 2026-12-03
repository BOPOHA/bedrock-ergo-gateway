# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Added OpenCode setup instructions and an example configuration. The instructions explain direct gateway access with `make run-openai` and access through LiteLLM with `make run`. The example uses the OpenCode 2.4.4 `providers` format, sends `max_completion_tokens`, and exposes the `low`, `medium`, `high`, `xhigh`, and `max` reasoning variants.
- Added a Known issues section and a Debug a request section to the README. They describe Claude Code in Bedrock mode that skips the proxy, the default Bedrock project permission, and how to test the gateway and the proxy with curl.
- `bedrock-ergo-claude` now honors `BEDROCK_MODEL` (and a new `--model` flag): `litellm.yaml` is a template with a `{{BEDROCK_MODEL}}` placeholder, so the model and inference profile follow `.env` instead of being hardcoded.
- Standardized on uv as the only package and tool manager, with a committed `uv.lock` for reproducible environments. pip is no longer used by the Makefile or CI.
- Documented the project's motivation for avoiding `AWS_BEARER_TOKEN_BEDROCK` and added AWS credential guidance for production, local development, and long-term keys.

## [0.1.0] - 2026-12-02

### Added

- OpenAI-compatible Amazon Bedrock gateway with SigV4 request signing.
- Support for Responses, Chat Completions, response retrieval/deletion, cancellation, client-side tools, and streaming.
- Local `GET /v1/models` and `GET /healthz` endpoints.
- Standard AWS credential-chain support, including SSO and refreshed credentials.
- Public boto3 endpoint resolution, including custom, FIPS, dual-stack, and partition-specific endpoints.
- Claude Code proxy launcher with a pinned LiteLLM version, health-gated startup, and process-group supervision.
- Configurable host, ports, model, region, log level, and LiteLLM version.
- HTTP/1.1 response handling with content-length forwarding and connection-delimited streaming.
- Request validation for transfer encoding, duplicate or invalid content lengths, and oversized bodies.
- Test suite with mocked Bedrock endpoints, plus CI, linting, packaging, and release automation.
- BSD 3-Clause license, contributor documentation, and security policy.
