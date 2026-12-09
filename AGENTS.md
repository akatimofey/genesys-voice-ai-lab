# Genesys Voice AI Lab engineering instructions

- Treat this repository as a lab PoC. Label work LOCAL or DEV Sandbox. Stop before any action in TEST, STAGING, or PROD unless the owner explicitly changes the scope and authorizes it.
- Read `PROJECT_STATE.md`, the relevant stage in `ROADMAP.md`, and any affected contract or decision before changing behavior. Define acceptance criteria for substantial work. Keep changes small, auditable, and reversible.
- Verify platform claims against official documentation or the installed version. Record the evidence, snapshot date, what was exercised, and what remains unverified. Keep code and technical documentation in English and owner reports in Russian.
- Default external systems to read-only. Genesys organization calls, paid provider calls, Proxmox and Cloudflare changes, endpoint publication, GitHub repository creation, and pushes require specific authorization. Keep DEV changes and prices or quotas separate from production assumptions.
- Use synthetic local fixtures. Never put keys, secrets, tokens, customer or personal data, raw payloads, or identifying call metadata in code, prompts, examples, reports, commits, or logs. Keep credentials in approved storage and only load them where needed. Keep genuine tenant artifacts outside Git.
- The owner approved independently authored implementation from official specifications. Public upstream `DOAGenesys/Speech_to_Speech_agents-AudioConnector` remains under a reuse hold. Keep upstream source, tests, and flow exports outside this repository. Record provenance without claiming legal clean-room status.
- The Architect engineer owns the flow and routing. Treat route defaults, variable types and names, credentials, tool permissions, and structured outputs as contracts. Preserve source assets before editing and keep a rollback path.
- Use explicit and bounded schemas, size limits, timeouts, retry decisions, and concurrency. Keep the provider, Genesys ingress, and optional tool boundaries observable through sanitized logs and metrics. Keep Data Actions, MCP, web search, and call recording out of the first lab baseline.
- Run tests and record exact results. Continue authorized LOCAL phases. Stop before deployment, public exposure, live API calls, and GitHub publication until their gates are approved.
- After each material phase, use `scripts/New-ReviewBundle.ps1` to create one sanitized ZIP with an index, manifest and checksums from the explicit allowlist. Verify it and give the owner its path and SHA-256. Keep real deployment coordinates in ignored `local-operator/` documentation outside all review and release artifacts.

## Release scope and stop conditions

- Build a practical tool that one maintainer can operate. Apply KISS and YAGNI. Favor working, verified software and the simplest sufficient design.
- Get explicit owner approval before adding features, dependencies, speculative abstractions, infrastructure, unmeasured optimization, optional refactors, architectural changes, documentation expansion for its own sake, or roadmap work. Require evidence of need before proposing a change.
- For each substantial change, state the problem, supporting evidence, effect on the current release, simpler alternatives, and maintenance cost for one maintainer. Record ideas outside the current deliverable in the backlog.
- `v0.1.0-alpha.1` is under feature freeze. The owner reopened original parity work for Gemini resumption and GPT-Live application-owned function tools, approved Phonic as the sixth adapter and authorized a unified deployment. Other new features require a separate owner decision. Keep this release a synthetic engineering lab for Genesys Sandbox.
- Treat research findings as proposals for the backlog. The owner chooses which proposals enter a release.
- Follow the release sequence of unified LOCAL qualification, private deployment, Genesys activation, and the first OpenAI Realtime and ElevenLabs DEV calls. GitHub publication and license choice remain separate owner decisions.
- Once the agreed criteria pass, stop implementation. Run the required final checks, update project state, build and verify the review bundle, and deliver the report. Resolve the mandatory security gates and record remaining risks for owner disposition. Extra improvement cycles, zero CVEs and absolute test coverage are outside this stopping rule.
