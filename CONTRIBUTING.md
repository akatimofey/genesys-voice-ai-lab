# Contributing

Use Python 3.12 and uv, and work against synthetic LOCAL fixtures.

~~~sh
uv sync --locked
uv run --locked pytest -p no:cacheprovider
~~~

- Add a targeted regression when existing tests cannot catch the change. Use fake peers for provider, Genesys API, and MCP checks.
- Verify platform claims against official specifications or the installed dependency. Document the version, what was exercised, and what remains unverified.
- Preserve Architect input names and types, routing behavior, authentication, and structured outputs unless the approved change updates the contract.
- Write code and technical documentation in English. Include the test results, relevant limitations, and the reason for the change in the pull request.
- Use original implementation and test material or record approved dependency provenance. Keep upstream source and exports, customer data, tenant artifacts, and secrets outside the repository.

Both source and documentation changes require review before a public release. Use the private reporting channel for security issues. [Provenance](docs/PROVENANCE.md) · [Security policy](SECURITY.md)
