"""Allow ``python -m bedrock_ergo_gateway`` to start the gateway."""

from bedrock_ergo_gateway.gateway import main

if __name__ == "__main__":
    raise SystemExit(main())
