# Security policy

## Supported scope

Genesys Voice AI Lab is an independent lab alpha. LOCAL testing uses synthetic data. Authorized DEV Sandbox testing uses dedicated credentials, an approved organization, and approved egress. Production qualification is outside this release.

## Reporting a vulnerability

Use the repository's **Security → Report a vulnerability** option when private vulnerability reporting is enabled. If the repository or form is unavailable, contact the owner through an established private channel. Share the affected version or commit, component, potential impact, and a short description with synthetic data. Keep credentials, tenant and session identifiers, customer data, logs with request content, and recordings out of the report.

Allow time for review and coordinate publication with the owner. Use the private channel for security issues and public issue forms for ordinary bugs. [GitHub private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)

## Operating the lab

Keep the Audio Connector signing material separate from provider and Genesys OAuth credentials. Use the signed exact route, organization binding, replay controls, and private health endpoints. Keep external tools and extra model requests disabled for the first DEV call. Follow the authorization and evidence gates before exposing an endpoint. [Security audit](docs/SECURITY_AUDIT.md) · [Deployment plan](docs/DEPLOYMENT_PLAN.md)
