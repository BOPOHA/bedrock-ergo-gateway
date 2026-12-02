# Security Policy

## Supported versions

Security fixes are applied to the latest released version. Older tags are not maintained.

## Reporting a vulnerability

Please report vulnerabilities privately through [GitHub Security Advisories](https://github.com/BOPOHA/bedrock-ergo-gateway/security/advisories/new) or by email to **vorona.tolik@gmail.com**.

Include:

- a description of the issue and its impact;
- steps to reproduce or a proof of concept;
- the affected version or commit;
- any suggested mitigation.

We aim to acknowledge reports within five business days. Please do not open a public issue until a fix has been released.

## Security model

This is a **local, single-user** gateway:

- It has no client authentication. The default bind address is `127.0.0.1`; exposing it to another interface gives every client access to your AWS credentials.
- It signs requests with the standard AWS credential chain. No long-lived AWS keys are stored by the project.
- It forwards only allowlisted headers and never forwards the client's `Authorization` header to AWS.
- It does not log request or response bodies.
- The Claude Code proxy uses a static local LiteLLM key (`sk-ergo-local`). This key is not an AWS credential and must not be reused elsewhere.

If you run the gateway on a shared host, remember that other local users may be able to connect to loopback ports.