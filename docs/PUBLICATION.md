# GitHub publication

The proposed repository is `akatimofey/genesys-voice-ai-lab`, with first tag `v0.1.0-alpha.1` and description “Self-hosted multi-provider speech-to-speech experimentation lab for Genesys Cloud CX engineers.” The previous read-only preflight found the CLI authenticated and the target lookup returned HTTP 404. Recheck after the owner approves publication.

## Owner gates

1. Record owner approval of release rights, Apache-2.0 and attribution. Include `LICENSE` and `NOTICE` in the checked publication tree. [Provenance](PROVENANCE.md)
2. Approve an exact public file list and review all commits and blobs reachable from the outgoing branch and tag. Use a clean publication checkout. Exclude real organization settings, credentials, operator-only material, captures, review archives, raw scan evidence, and upstream source and exports.
3. Review the locked application dependency scan and the exact built image scan. Record the disposition of any findings. Complete installation, synthetic tests, container qualification and release notes for the commit being published. [Release notes](RELEASE_NOTES.md) · [Test strategy](TEST_STRATEGY.md)
4. Approve GitHub creation, the initial private push, and the final public visibility and prerelease operations. DEV tenant activation, paid provider traffic and production readiness have separate scopes.

## Candidate public files

The owner approved the following 86 paths for the first alpha. Operator-only reports, `evidence/`, `PROJECT_STATE.md`, generated bundles and environment files stay in the local review area.

~~~text
.dockerignore
.github/ISSUE_TEMPLATE/bug_report.yml
.github/pull_request_template.md
.github/workflows/ci.yml
.gitignore
AGENTS.md
CHANGELOG.md
CONTRIBUTING.md
Dockerfile
LICENSE
NOTICE
README.md
README.ru.md
README.uk.md
ROADMAP.md
SECURITY.md
architect/first-dev-flow.md
assets/banner.svg
assets/logo.svg
compose.dev.yaml
compose.yaml
config/local.example.toml
config/multi-provider.example.toml
config/openai-dev.example.toml
config/unified-local.example.toml
docs/ARCHITECT_CONTRACT.md
docs/ARCHITECT_QUICKSTART.md
docs/ARCHITECTURE.md
docs/DECISIONS.md
docs/DEPENDENCY_LICENSES.json
docs/DEPLOYMENT_PLAN.md
docs/FEATURE_PARITY_MATRIX.md
docs/LIVE_COMPARISON.csv
docs/LIVE_COMPARISON.md
docs/PROTOCOL_CONFORMANCE.md
docs/PROVENANCE.md
docs/PROVIDER_CAPABILITIES.md
docs/PUBLICATION.md
docs/RELEASE_NOTES.md
docs/RISKS.md
docs/SECURITY_AUDIT.md
docs/STAGE_00_DEPLOYMENT_PLAN.md
docs/TEST_STRATEGY.md
docs/TOOL_INTEGRATIONS.md
docs/UPSTREAM_AUDIT.md
docs/en/GUIDE.md
docs/ru/GUIDE.md
docs/uk/GUIDE.md
fixtures/README.md
pyproject.toml
requirements.lock
scripts/New-LocalFixture.ps1
scripts/New-ReviewBundle.ps1
scripts/release-allowlist.txt
scripts/synthetic_smoke.py
src/voice_ai_lab/__init__.py
src/voice_ai_lab/__main__.py
src/voice_ai_lab/audio.py
src/voice_ai_lab/audiohook.py
src/voice_ai_lab/configuration.py
src/voice_ai_lab/contracts.py
src/voice_ai_lab/fake.py
src/voice_ai_lab/integrations/__init__.py
src/voice_ai_lab/integrations/data_actions.py
src/voice_ai_lab/integrations/http.py
src/voice_ai_lab/integrations/mcp.py
src/voice_ai_lab/integrations/policy.py
src/voice_ai_lab/providers/__init__.py
src/voice_ai_lab/providers/_transport.py
src/voice_ai_lab/providers/elevenlabs.py
src/voice_ai_lab/providers/gemini.py
src/voice_ai_lab/providers/gpt_live.py
src/voice_ai_lab/providers/grok.py
src/voice_ai_lab/providers/openai_realtime.py
src/voice_ai_lab/providers/phonic.py
src/voice_ai_lab/security.py
tests/audiohook_fixtures.py
tests/test_audio.py
tests/test_audiohook.py
tests/test_configuration.py
tests/test_integrations.py
tests/test_providers.py
tests/test_providers_additional.py
tests/test_security.py
tests/test_unified_providers.py
uv.lock
~~~

## Prepare the publication checkout

Create a UTF-8 text file outside the checkout with one approved relative file path per line. Use the approved branch `main` and stage the literal paths only. Review the staged diff and all reachable outgoing history before pushing. If prior commits contain material outside the approved scope, use a fresh publication checkout with a new approved history.

~~~powershell
git status --short
git branch --show-current
$allowlist = Read-Host 'Absolute path to the owner-approved public file list'
git --literal-pathspecs add --pathspec-from-file="$allowlist"
git diff --cached --name-status
git diff --cached --check
~~~

After review, commit the approved tree with the owner's verified Git identity. Confirm the committed file list and outgoing history on `main` before proceeding.

~~~powershell
git ls-tree -r --name-only main
git log --format="%h %s" --name-only main
gh api user --jq '.login'
gh api repos/akatimofey/genesys-voice-ai-lab --jq '.full_name'
~~~

Continue only when the login is `akatimofey`, the target is unoccupied, and the checked-out history is cleared for publication. An existing repository or ambiguous result requires owner review.

## Create, verify and publish

The owner runs these commands after the gates pass. Begin with a private repository and the reviewed `main` branch. Add the dedicated `release-github` remote only when that remote name is unused.

~~~powershell
gh repo create akatimofey/genesys-voice-ai-lab --private --description "Self-hosted multi-provider speech-to-speech experimentation lab for Genesys Cloud CX engineers."
git remote add release-github https://github.com/akatimofey/genesys-voice-ai-lab.git
git push -u release-github main:main
gh repo edit akatimofey/genesys-voice-ai-lab --default-branch main --add-topic "genesys-cloud,genesys,audiohook,speech-to-speech,voice-ai,realtime-api,voice-agents,openai,elevenlabs,gemini-live,grok,phonic,mcp,python,docker"
gh run list --repo akatimofey/genesys-voice-ai-lab --branch main --workflow ci.yml
~~~

Verify that the first CI run succeeded for the exact candidate commit. Create the annotated tag and draft the prerelease using reviewed notes.

~~~powershell
git tag -a v0.1.0-alpha.1 main -m "Genesys Voice AI Lab v0.1.0-alpha.1"
git push release-github refs/tags/v0.1.0-alpha.1
gh release create v0.1.0-alpha.1 --repo akatimofey/genesys-voice-ai-lab --verify-tag --draft --prerelease --title "v0.1.0-alpha.1" --notes-file docs/RELEASE_NOTES.md
~~~

After final owner review of repository contents, visibility and the draft, publish the repository and prerelease. Verify the public branch, release, and reported CI state afterward. Add a CI badge only when it links to the repository's actual workflow.

~~~powershell
gh repo edit akatimofey/genesys-voice-ai-lab --visibility public --accept-visibility-change-consequences
gh release edit v0.1.0-alpha.1 --repo akatimofey/genesys-voice-ai-lab --draft=false
gh release view v0.1.0-alpha.1 --repo akatimofey/genesys-voice-ai-lab
~~~

Enable private vulnerability reporting in repository settings after opening visibility. Use the original SVG as the README banner. For the social preview, export the banner as a 1280 × 640 PNG under 1 MB and upload it in **Settings → Social preview**. [GitHub private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository) · [GitHub social preview](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/customizing-your-repositorys-social-media-preview)

Command references. [Repository creation](https://cli.github.com/manual/gh_repo_create) · [Repository settings](https://cli.github.com/manual/gh_repo_edit) · [Draft prerelease](https://cli.github.com/manual/gh_release_create) · [Release publication](https://cli.github.com/manual/gh_release_edit)
