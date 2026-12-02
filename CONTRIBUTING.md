# Contributing

Thank you for considering a contribution. This project values small, reviewable changes and clear operational behaviour.

## Development setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first, then:

```bash
git clone https://github.com/BOPOHA/bedrock-ergo-gateway.git
cd bedrock-ergo-gateway
make build
```

`make build` runs `uv sync --extra dev`, which creates `.venv` from `uv.lock` and installs the project in editable mode with the development dependencies. uv is the only package manager used by the project; do not add pip-based setup steps.

## Workflow

1. Create a branch from `main`.
2. Make your change, including tests and documentation where appropriate.
3. Run the full local check:

   ```bash
   make test
   make lint
   ```

4. Commit with a clear, imperative message (for example, `Fix endpoint resolution for FIPS regions`).
5. Open a pull request against `main` and describe the motivation, behaviour change, and verification steps.

## Guidelines

- Keep the gateway small and auditable. It is a local security boundary, not a general-purpose proxy.
- Do not log request bodies, response bodies, credentials, or signed headers.
- Preserve the header allowlists. New forwarded headers must be justified in the pull request.
- Add tests for new routes, error paths, and signing behaviour. Tests must not call AWS.
- Keep Python 3.10 compatibility and the existing public CLI behaviour unless a change is discussed first.
- If you change dependencies in `pyproject.toml`, run `make lock` and commit `uv.lock`.
- Update `CHANGELOG.md` for user-visible changes.

## Reporting security issues

Please do not open public issues for security vulnerabilities. Follow [SECURITY.md](SECURITY.md) instead.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By participating, you agree to uphold it.