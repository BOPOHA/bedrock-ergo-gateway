# Bedrock Ergo Gateway

[![CI](https://github.com/BOPOHA/bedrock-ergo-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/BOPOHA/bedrock-ergo-gateway/actions/workflows/ci.yml)
[![License: BSD-3-Clause](https://img.shields.io/badge/license-BSD--3--Clause-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

Run a local, OpenAI-compatible API for Amazon Bedrock. The gateway signs every request with your AWS credentials, so a Bedrock API key is not required. It supports the Responses and Chat Completions APIs, client-side tools, and streaming, and it includes a supervised LiteLLM proxy for Claude Code.

> **Local by design.** The gateway has no client authentication. It binds to `127.0.0.1` by default; anyone who can reach it can use your AWS credentials to invoke Bedrock. Do not expose it to an untrusted network.

## Why this project

The [Amazon Bedrock Ergo coding tools guide](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0-coding-tools.html) was the starting point for this project. Its `AWS_BEARER_TOKEN_BEDROCK` approach did not fit how I want to handle credentials: it is another secret to store, rotate, and protect. This gateway does not use that variable; it signs requests with IAM credentials from the standard AWS credential chain, so IAM Identity Center, instance roles, task roles, and normal AWS credential rotation work without putting a Bedrock API key in `.env`.

Any AWS profile works, whether it uses static access keys or IAM Identity Center (SSO). Temporary credentials are strongly preferred.

## Architecture

```text
OpenAI-compatible client ──► http://127.0.0.1:8000/v1 ──► Bedrock Runtime
                                  (SigV4 gateway)

Claude Code ──► LiteLLM :8000 ──► SigV4 gateway :8001 ──► Bedrock Runtime
```

- **Gateway** (`bedrock-ergo-gateway`): validates the small set of supported routes, signs requests with SigV4, and streams responses back. It uses the standard AWS credential chain, including `AWS_PROFILE`, SSO, instance roles, and refreshed credentials.
- **Claude Code proxy** (`bedrock-ergo-claude`): starts the gateway, waits for its health check, and runs a pinned LiteLLM version as an Anthropic-compatible translation layer.

## Requirements

- Python 3.10 or later (uv can install it for you)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) for the Python environment and the Claude Code proxy
- An AWS profile or role with permission to invoke the model and its inference profile
- An AWS Region where the model is available

For an SSO profile, run `aws sso login --profile YOUR_PROFILE` first. See the [AWS prerequisites](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-prereq.html) and the [Ergo coding tools guide](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0-coding-tools.html). Responses API calls can also require permission for the default Bedrock project.

## Quick start

```bash
cp .env.example .env
$EDITOR .env          # set AWS_PROFILE and, if needed, AWS_REGION
make build
make run-openai       # OpenAI-compatible gateway on http://127.0.0.1:8000/v1
```

For Claude Code:

```bash
make run              # LiteLLM on :8000, gateway on :8001
```

`.env` is optional and is loaded as shell commands by the `make` targets. Its values take precedence over variables already in the shell. Keep it local and free of secrets; AWS credentials belong in the standard AWS credential chain. Git ignores `.env`.

## Tooling

uv is the only package and tool manager used by this repository:

- `uv sync --extra dev` creates `.venv` and installs the locked project dependencies from `uv.lock`.
- `uv tool run` runs the pinned LiteLLM CLI in an isolated environment, so its dependencies never mix with the gateway's.
- There are no pip commands in the Makefile or CI.

After changing dependencies in `pyproject.toml`, run `make lock` (or `uv lock`) and commit `uv.lock`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `AWS_PROFILE` | — | AWS profile used for credentials |
| `AWS_REGION` | profile region | Bedrock Region; `AWS_DEFAULT_REGION` also works |
| `BEDROCK_MODEL` | `global.amazon.ergo-1.0` | Model or inference profile ID: returned by `GET /v1/models` and, for `make run`, substituted into the LiteLLM config. |
| `GATEWAY_HOST` | `127.0.0.1` | Bind address for both services |
| `GATEWAY_PORT` | `8000` | Standalone gateway port (`make run-openai`) |
| `BEDROCK_GATEWAY_PORT` | `8001` | Internal gateway port for the Claude Code proxy (`make run`) |
| `LITELLM_PORT` | `8000` | Claude Code proxy port |
| `LITELLM_VERSION` | `1.112.0` | Pinned LiteLLM version run through `uv` |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |

Command-line flags override environment variables. Run `bedrock-ergo-gateway --help` or `bedrock-ergo-claude --help` for details.

`AWS_REGION` takes priority over the profile Region. The gateway resolves the Bedrock Runtime endpoint through boto3, so custom endpoints, FIPS, dual-stack, and partition-specific hostnames are honoured.

## Use

### OpenAI-compatible clients

Set the base URL to `http://127.0.0.1:8000/v1`. If a client requires an API key, use any placeholder; the gateway does not forward it to AWS.

```bash
curl http://127.0.0.1:8000/v1/responses \
  -H 'Content-Type: application/json' \
  -d '{"model":"global.amazon.ergo-1.0","input":"Hello","max_output_tokens":8192,"reasoning":{"effort":"medium"}}'
```

Use `global.amazon.ergo-1.0` or a Region-specific inference profile such as `us.amazon.ergo-1.0` as the model. The base model ID cannot be invoked directly. Ergo requires reasoning, and AWS recommends an output limit of at least 8192 tokens. Bedrock charges for inference.

The Responses API stores responses by default. Set `store` to `false` if you do not want Bedrock to retain them. See the [AWS Responses API documentation](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html) for retention and cross-Region behaviour.

### OpenCode

Install [OpenCode](https://opencode.ai/docs/). This example uses the configuration format for OpenCode 2.4.4.

Set your AWS profile in `.env`, as shown in [Quick start](#quick-start). **Both `make run-openai` and `make run` work with OpenCode.** Choose a command from this table. The ports shown are the defaults.

| Command | Request path | OpenCode base URL |
| --- | --- | --- |
| `make run-openai` | OpenCode → gateway on `8000` → Bedrock | `http://127.0.0.1:8000/v1` |
| `make run` | OpenCode → LiteLLM on `8000` → gateway on `8001` → Bedrock | `http://127.0.0.1:8000/v1` |

Use `make run-openai` to connect directly to the gateway. Use `make run` to use OpenCode and Claude Code with the same services. LiteLLM supports both the OpenAI and Anthropic APIs. It checks the local access key and can change request parameters. The supplied LiteLLM configuration sets medium reasoning and drops unsupported parameters. Both commands use the same AWS credential chain.

For a direct connection, start the gateway from this repository:

```bash
make run-openai
```

Keep the gateway running. In a second terminal, add the settings from [`examples/opencode.json`](examples/opencode.json) to `opencode.json` in the project where you want to use OpenCode. You can also add them to `~/.config/opencode/opencode.json` for all projects. If the file already exists, merge the settings into it.

The example defines the `bedrock-ergo` provider. It uses the Chat Completions API at `http://127.0.0.1:8000/v1`. The example works with either command. With `make run-openai`, the gateway ignores the `sk-ergo-local` key. With `make run`, LiteLLM requires that key. It is a local access key, not an AWS credential. The gateway signs requests with its AWS credentials and does not send the local key to AWS. OpenCode does not need an AWS profile or a Bedrock API key.

Start OpenCode in your project directory:

```bash
opencode
```

If `opencode` is not in `PATH`, use `~/.opencode/bin/opencode`. The configured model is `bedrock-ergo/global.amazon.ergo-1.0`. Use `/models` to select it in an existing session.

The example sets `settings.reasoningEffort` to `medium` and `limit.output` to `8192`. It also sets `compatibility.maxTokensField` to `max_completion_tokens`, the output-limit field used by the AWS Ergo Chat Completions examples. The `capabilities.reasoning.effort` list exposes the `low`, `medium`, `high`, `xhigh`, and `max` variants. Ergo always reasons. Do not set the effort to `none`; Bedrock returns a 400 error. You can increase `limit.output` for longer answers, up to `131072` tokens. Each request reserves its output limit against your Bedrock quota. The context limit is `1048568` tokens.

If you change `BEDROCK_MODEL`, use the same inference profile ID as the key in `providers.bedrock-ergo.models` and in the top-level `model` value. For example, use `us.amazon.ergo-1.0` and `bedrock-ergo/us.amazon.ergo-1.0`. If you change `GATEWAY_PORT` for `make run-openai` or `LITELLM_PORT` for `make run`, update `settings.baseURL`.

If `make run` already works with OpenCode, keep your setup. No port change is required. To connect directly to the gateway while `make run` is running, you can set `settings.baseURL` to `http://127.0.0.1:8001/v1`. This connection skips LiteLLM.

See the OpenCode [provider guide](https://opencode.ai/docs/providers/) and [configuration guide](https://opencode.ai/docs/config/) for more settings.

### Claude Code

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run `make run`. The first start downloads the pinned LiteLLM release.

Configure Claude Code with the local URL and key:

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:8000
export ANTHROPIC_AUTH_TOKEN=sk-ergo-local
export ANTHROPIC_MODEL=global.amazon.ergo-1.0
export ANTHROPIC_SMALL_FAST_MODEL=global.amazon.ergo-1.0
claude
```

Do **not** set `CLAUDE_CODE_USE_BEDROCK` for this setup; Claude Code talks to LiteLLM, and LiteLLM talks to the gateway.

The LiteLLM configuration is a template, [`bedrock_ergo_gateway/litellm.yaml`](bedrock_ergo_gateway/litellm.yaml): `{{BEDROCK_MODEL}}` is replaced with `BEDROCK_MODEL` (or `--model`) at start, so the model name Claude Code sees follows your `.env`. Set `ANTHROPIC_MODEL` and `ANTHROPIC_SMALL_FAST_MODEL` to the same value. The local access key is `sk-ergo-local`.

### Codex

Add this to `~/.codex/config.toml`:

```toml
model = "global.amazon.ergo-1.0"
model_provider = "bedrock-ergo"
model_reasoning_effort = "medium"
web_search = "disabled"
model_context_window = 1048568

[model_providers.bedrock-ergo]
name = "Bedrock Ergo Gateway"
base_url = "http://127.0.0.1:8000/v1"
wire_api = "responses"
```

## Known issues

This section gives information only. It does not change any default.

### Claude Code does not use the proxy and returns `400 Request metadata contains a value that violates the regular expression`

**Symptom.** You set `ANTHROPIC_BASE_URL` to the proxy address. Claude Code shows `Amazon Bedrock` in its banner. It says the model is not recognized. The first request fails with `API Error: 400 Request metadata contains a value that violates the regular expression`. The proxy log shows no request.

**Cause.** The Claude Code settings turn on Bedrock mode. The `env` block of `~/.claude/settings.json` contains `"CLAUDE_CODE_USE_BEDROCK": "1"`. Claude Code applies the `env` block of a settings file after the shell environment. Your shell exports for the proxy have no effect. Claude Code sends the request, with `metadata.user_id`, directly to Bedrock. Bedrock rejects the metadata for Ergo. The proxy and the gateway are not involved.

**Test results.** We pointed Claude Code at a local listener and recorded if a request arrived. The global settings file had `CLAUDE_CODE_USE_BEDROCK` set to `1`.

| How `CLAUDE_CODE_USE_BEDROCK` was set | Result |
| --- | --- |
| Shell: `export CLAUDE_CODE_USE_BEDROCK=0`, or `CLAUDE_CODE_USE_BEDROCK=0 claude` | Bedrock mode stayed on. No request arrived. |
| `--settings file.json` with `{"env": {"CLAUDE_CODE_USE_BEDROCK": "0"}}` | A request arrived. |
| `--settings file.json` with `{"env": {"CLAUDE_CODE_USE_BEDROCK": ""}}` | A request arrived. |

We also sent a captured Claude Code request through the proxy. The request used adaptive thinking, streaming, and `metadata.user_id` as a JSON string. The proxy returned a normal streamed response.

**Suggested workaround (optional).** Use a second settings file that turns off Bedrock mode for one run. A second settings file can override the global file. A shell variable cannot. Save this text as `claude-ergo.json` in any directory:

```json
{
  "env": {
    "CLAUDE_CODE_USE_BEDROCK": "0",
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:8000",
    "ANTHROPIC_AUTH_TOKEN": "sk-ergo-local",
    "ANTHROPIC_MODEL": "global.amazon.ergo-1.0",
    "ANTHROPIC_SMALL_FAST_MODEL": "global.amazon.ergo-1.0"
  }
}
```

Start Claude Code with this command:

```bash
claude --settings claude-ergo.json
```

Use the same model ID as `BEDROCK_MODEL`. Only this run is affected. Your usual Bedrock setup does not change. A `.claude/settings.local.json` file in the project directory also works, but it applies to each session that starts there. You can also remove `CLAUDE_CODE_USE_BEDROCK` from the global settings. Then any other Bedrock use of Claude Code stops working.

### `403` with `bedrock:InvokeModel` on `project/default`

The Responses API checks `bedrock:InvokeModel` on the default Bedrock project. An example of the resource is `arn:aws:bedrock:<region>:<account>:project/default`. The API checks this resource and the model. If your IAM policy lists each model, add the project ARN as a separate statement. This statement does not give access to any model.

## Debug a request

Use these steps to find which part of the setup fails. Do the steps in order.

1. Make sure the AWS credentials are valid:

   ```bash
   aws sts get-caller-identity --profile YOUR_PROFILE
   ```

   If the command fails, run `aws sso login --profile YOUR_PROFILE`.

2. Make sure the model ID exists in your account and Region:

   ```bash
   aws bedrock list-inference-profiles --type-equals SYSTEM_DEFINED \
     --query "inferenceProfileSummaries[?contains(inferenceProfileId, 'ergo')].inferenceProfileId" \
     --profile YOUR_PROFILE --region YOUR_REGION
   ```

3. Send a request to the gateway. This skips LiteLLM and Claude Code. With `make run`, the gateway uses port `8001`. With `make run-openai`, it uses port `8000`.

   ```bash
   curl -s http://127.0.0.1:8001/v1/responses \
     -H 'Content-Type: application/json' \
     -d '{"model":"YOUR_MODEL_ID","input":"ping","max_output_tokens":8192,"reasoning":{"effort":"medium"}}'
   ```

   If this request fails, the problem is in AWS access or in the model ID.

4. Send a request to the Claude Code proxy (`make run` only):

   ```bash
   curl -s http://127.0.0.1:8000/v1/messages \
     -H 'Authorization: Bearer sk-ergo-local' \
     -H 'Content-Type: application/json' \
     -H 'anthropic-version: 2023-06-01' \
     -d '{"model":"YOUR_MODEL_ID","max_tokens":8192,"messages":[{"role":"user","content":"ping"}]}'
   ```

   If step 3 works and this request fails, check the model name in the LiteLLM config. Use `GET http://127.0.0.1:8000/v1/models` with the same `Authorization` header to see the names.

5. If steps 3 and 4 work and Claude Code fails, Claude Code does not use the proxy. See the first known issue above.

A `403` response names the action and the resource that AWS denied. Read the `is not authorized to perform` text. Add the named action on the named resource to the IAM policy of the role that you use. Use `aws sts get-caller-identity` to see which role you use.

## Security

- The gateway has **no client authentication**. Keep it on a trusted interface, preferably `127.0.0.1`.
- Requests are signed with your AWS credentials. Treat access to the gateway as access to Bedrock.
- Only an allowlist of request and response headers is forwarded. Client `Authorization` headers are never sent to AWS.
- Request and response bodies are not logged.
- The Claude Code proxy uses a local LiteLLM master key (`sk-ergo-local`). It is not an AWS credential.
- See [SECURITY.md](SECURITY.md) for vulnerability reporting.

### AWS credential guidance

- **Production on AWS:** avoid `AWS_BEARER_TOKEN_BEDROCK` altogether. Use native IAM roles — EC2 instance profiles, ECS task roles, or Lambda execution roles — so the AWS SDK rotates temporary credentials automatically with zero static secrets.
- **Local development:** use IAM Identity Center (`aws sso login`). If a tool requires a Bedrock API key, prefer a short-term key so an accidental leak expires within hours.
- **If a long-term key is unavoidable:** use it only for third-party tools that cannot authenticate through IAM/STS. Set a strict expiration, replace the default `AmazonBedrockLimitedAccess` policy with least-privilege permissions (for example, `bedrock:InvokeModel` on specific model ARNs), and store it in a secrets manager rather than a `.env` file.

## Development

```bash
make build    # sync .venv from uv.lock with development tools
make test     # run the test suite (no AWS credentials required)
make lint     # ruff check and formatting check
make format   # apply ruff fixes and formatting
make dist     # build wheel/sdist and validate package metadata
make clean    # remove the virtual environment and caches
```

Tests mock the Bedrock HTTP endpoint, so they run offline and do not create AWS resources.

## Releasing

This project follows [Semantic Versioning](https://semver.org/). To cut a release:

1. Update `__version__` in `bedrock_ergo_gateway/__init__.py`.
2. Move the relevant entries in [CHANGELOG.md](CHANGELOG.md) under a new version heading.
3. Run `uv lock` if dependencies changed and commit `uv.lock`.
4. Commit, tag as `vX.Y.Z`, and push the tag. The release workflow builds the distributions and creates a GitHub release.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

BSD 3-Clause License. See [LICENSE](LICENSE).

This project is independent and is not affiliated with or endorsed by Amazon Web Services or Anthropic. Amazon Bedrock and Claude are trademarks of their respective owners.
