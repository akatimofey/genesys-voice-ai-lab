# Unified DEV Sandbox deployment

Install from the exact GitHub release tag on the existing lab VM within the operator's approved window. The previously verified unified ZIP remains available for the archived offline qualification. One image and one Compose service support all six adapters. Start privately with the existing tunnel on its 404 response. Use an operator-owned release directory and a separate runtime directory. [Historical Stage 00 design](STAGE_00_DEPLOYMENT_PLAN.md)

## Install the tag on Ubuntu Server 24.04 LTS

Use the existing Ubuntu VM and its installed Docker Engine with Compose v2. From the VM console, verify `git --version`, `openssl version`, `docker version` and `docker compose version`. Install missing Git or OpenSSL through Ubuntu's package manager. If Docker needs maintenance, follow the official Ubuntu instructions separately. Keep the existing tunnel returning 404 during the private smoke. [Docker Engine on Ubuntu](https://docs.docker.com/engine/install/ubuntu/)

Clone the annotated release tag into a versioned directory. Compare the printed commit to the GitHub release commit before building. Use owner-authenticated Git access while the repository is private.

```bash
export LAB_HOME="$HOME/genesys-voice-ai-lab"
export LAB_TAG='v0.1.0-alpha.1'
export LAB_IMAGE="genesys-voice-ai-lab:${LAB_TAG#v}"
export LAB_RELEASE="$LAB_HOME/releases/$LAB_TAG"
export LAB_STATE_DIR="$LAB_HOME/runtime/local-fake"
install -d -m 0700 "$LAB_HOME/releases" "$LAB_HOME/runtime"
git clone --branch "$LAB_TAG" --single-branch https://github.com/akatimofey/genesys-voice-ai-lab.git "$LAB_RELEASE"
cd "$LAB_RELEASE"
test "$(git cat-file -t "refs/tags/$LAB_TAG")" = tag
test "$(git rev-parse HEAD)" = "$(git rev-parse "$LAB_TAG^{commit}")"
git rev-parse HEAD
```

Generate the synthetic fixture once using these Ubuntu commands. The separate runtime directory persists across tag upgrades. The subshell stops if that directory already exists.

```bash
(
  set -eu
  umask 077
  mkdir "$LAB_STATE_DIR"
  install -d -m 0750 "$LAB_STATE_DIR/secrets"
  install -m 0640 config/unified-local.example.toml "$LAB_STATE_DIR/active.toml"
  openssl rand -hex 32 > "$LAB_STATE_DIR/secrets/genesys-api-key"
  openssl rand -base64 32 > "$LAB_STATE_DIR/secrets/genesys-signing-secret"
  sudo chgrp 10001 "$LAB_STATE_DIR/active.toml" "$LAB_STATE_DIR/secrets" \
    "$LAB_STATE_DIR/secrets/genesys-api-key" "$LAB_STATE_DIR/secrets/genesys-signing-secret"
  chmod 0640 "$LAB_STATE_DIR/secrets/genesys-api-key" "$LAB_STATE_DIR/secrets/genesys-signing-secret"
)
docker compose -p voice-ai-lab config --quiet
docker compose -p voice-ai-lab build
docker compose -p voice-ai-lab up -d --wait --no-build
docker compose -p voice-ai-lab exec -T bridge python -c "from urllib.request import urlopen; print([urlopen('http://127.0.0.1:8080'+path,timeout=2).status for path in ('/healthz','/readyz')])"
docker compose -p voice-ai-lab exec -T bridge python - --config /etc/voice-ai-lab/active.toml --all-profiles < scripts/synthetic_smoke.py
```

Expect two HTTP 200 responses and 11 smoke passes. Run the [signed WSS and live steps](#prepare-the-lab-profiles-and-signed-wss) in a separately authorized window. Use `$LAB_HOME/runtime/live` for `active.toml` and `secrets/`, with the same read permissions. Place approved Genesys and provider secret files there through the operator's secret store. Keep only the keys for the profiles in the current window.

### Upgrade to another release tag

Record the current release, image ID, selected runtime directory and tunnel state. With the tunnel returning 404, choose the exact next annotated tag and build from a new checkout. Run the local smoke before switching back to the approved live runtime. Keep the previous checkout, image and runtime files.

```bash
read -r -p 'Next approved release tag: ' NEXT_TAG
git check-ref-format "refs/tags/$NEXT_TAG"
(
  set -eu
  NEXT_RELEASE="$LAB_HOME/releases/$NEXT_TAG"
  git clone --branch "$NEXT_TAG" --single-branch https://github.com/akatimofey/genesys-voice-ai-lab.git "$NEXT_RELEASE"
  cd "$NEXT_RELEASE"
  test "$(git cat-file -t "refs/tags/$NEXT_TAG")" = tag
  test "$(git rev-parse HEAD)" = "$(git rev-parse "$NEXT_TAG^{commit}")"
  export LAB_IMAGE="genesys-voice-ai-lab:${NEXT_TAG#v}"
  export LAB_STATE_DIR="$LAB_HOME/runtime/local-fake"
  docker compose -p voice-ai-lab build
  docker compose -p voice-ai-lab up -d --wait --no-build --force-recreate
  docker compose -p voice-ai-lab exec -T bridge python - --config /etc/voice-ai-lab/active.toml --all-profiles < scripts/synthetic_smoke.py
)
```

### Roll back to the preceding tag

Restore the tunnel's 404 response before changing the service. Start the retained image from the previous checkout and verify it privately. Use the existing approved live procedure again only after that check. Before a preceding Git tag exists, use the retained known-good image, checkout and runtime recorded for the previous deployment.

```bash
read -r -p 'Previous approved release tag: ' PREVIOUS_TAG
git check-ref-format "refs/tags/$PREVIOUS_TAG"
(
  set -eu
  cd "$LAB_HOME/releases/$PREVIOUS_TAG"
  test "$(git rev-parse HEAD)" = "$(git rev-parse "$PREVIOUS_TAG^{commit}")"
  export LAB_IMAGE="genesys-voice-ai-lab:${PREVIOUS_TAG#v}"
  export LAB_STATE_DIR="$LAB_HOME/runtime/local-fake"
  docker image inspect "$LAB_IMAGE" >/dev/null
  docker compose -p voice-ai-lab up -d --wait --no-build --force-recreate
  docker compose -p voice-ai-lab exec -T bridge python - --config /etc/voice-ai-lab/active.toml --all-profiles < scripts/synthetic_smoke.py
)
```

## Private synthetic verification

From the exact extracted ZIP, generate a fresh fixture with PowerShell 7 or transfer a generated synthetic fixture through the approved path:

```powershell
./scripts/New-LocalFixture.ps1 -Unified -Directory '<synthetic-runtime-directory>'
```

The service UID/GID `10001:10001` needs read and directory traversal access for `active.toml` and the two synthetic secret files. Verify the resolved paths and permissions on the host. Keep provider-key files out of the synthetic profile.

```bash
export LAB_IMAGE='genesys-voice-ai-lab:unified-alpha.1'
export LAB_STATE_DIR='<synthetic-runtime-directory>'
docker compose -p voice-ai-lab-smoke config --quiet
docker compose -p voice-ai-lab-smoke up --build --wait --wait-timeout 45
docker compose -p voice-ai-lab-smoke exec -T bridge python -c "from urllib.request import urlopen; print([urlopen('http://127.0.0.1:8080'+p, timeout=2).status for p in ('/healthz','/readyz')])"
docker compose -p voice-ai-lab-smoke exec -T bridge python - --config /etc/voice-ai-lab/active.toml --all-profiles < scripts/synthetic_smoke.py
docker compose -p voice-ai-lab-smoke stop --timeout 20
docker compose -p voice-ai-lab-smoke ps -a
docker compose -p voice-ai-lab-smoke down
```

Record the archive SHA, image ID, one internal network, sole loopback publish, checks on the two health routes, signed probe, six profile selections, PCMU, barge-in, completion, escalation, failure and exit code 0. The Docker Desktop validation ran inside the container. Internal bridge access to the Docker host's own gateway can differ by engine and configuration. Use a supported patched Docker Engine and keep sensitive host services off that bridge. [Docker port publishing and gateway modes](https://docs.docker.com/engine/network/port-publishing/)

## Prepare the lab profiles and signed WSS

1. Copy the [six-profile example](../config/multi-provider.example.toml) to the approved live runtime directory as `active.toml`. Keep the Audio Connector credentials in its `secrets/` directory and set the signed authority, organization and exact route privately. Add only the initial OpenAI and ElevenLabs keys. Add other keys or set individual profiles to `enabled = false` as needed. The default profile must be named and enabled. A missing default key leaves admission available and its calls take Failure. Start from the baseline with tool grants and summaries off.
2. Run `docker compose -p voice-ai-lab run --rm --no-deps bridge --config /etc/voice-ai-lab/active.toml --check-config` with `LAB_STATE_DIR` pointing to the candidate directory. Inspect `available_profiles` and `unavailable_profiles`. Health/readiness describe the bridge. Provider entitlements and outbound TLS require the separate owner test.
3. Validate the existing VM's forwarded-container egress before using `compose.dev.yaml`. The overlay enables a regular bridge and keeps the declared host publish at `127.0.0.1:8080`. It does not filter destinations. Allow only the TCP 443 origins for approved profiles, approved DNS and optional approved integration endpoints. Keep container-to-host bridge input, management, metadata, direct external 8080 and IPv6 under the same policy. Cloudflared uses its own host-level egress. [Docker forwarding hooks](https://docs.docker.com/engine/network/firewall-iptables/) · [Docker nftables notes](https://docs.docker.com/engine/network/firewall-nftables/)
4. After the owner accepts the known residual findings and approves the signed tunnel test, temporarily expose only the exact signed base probe path, with the rest of tunnel ingress returning 404. Keep provider egress blocked and the provider-key files absent. Use the approved Lab authority and credential pair and preserve the original Host, target and signature headers. Verify signed acceptance and unsigned/off-path rejection. Open the approved Connector ID call path only after the separate Genesys activation, egress, model/voice and spend approvals. [Cloudflare origin parameters](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/origin-parameters/) · [Architect handoff](ARCHITECT_QUICKSTART.md)

Approved voice origins by profile are `api.openai.com` (both OpenAI adapters), `api.elevenlabs.io`, `generativelanguage.googleapis.com`, `api.x.ai` and `api.phonic.ai`. For the first authorized window use only the selected profiles' origins. Leave optional Grok search and Phonic agent-side integrations off for baseline comparisons.

```bash
export LAB_IMAGE='genesys-voice-ai-lab:unified-alpha.1'
export LAB_STATE_DIR='<approved-live-runtime-directory>'
docker compose -p voice-ai-lab -f compose.yaml -f compose.dev.yaml config --quiet
docker compose -p voice-ai-lab -f compose.yaml -f compose.dev.yaml up -d --wait --no-build
```

Build and qualify that image tag from the current extracted package first. Leave egress and Cloudflare under operator control. When enabled for a synthetic test, `debug = true` logs redacted timings, selected profile and provider outcome. A profile change applies with a controlled recreation using the approved config directory.

## Update and rollback

Use a distinct image tag and runtime directory per candidate. Record the previous image ID, exact config directory, ZIP SHA and prior ingress state. After offline checks use `up -d --wait --no-build --force-recreate` with the same project and new image/config paths. On failure restore the tunnel's 404 response, stop the test bridge, point `LAB_IMAGE` and `LAB_STATE_DIR` at the retained values and start the approved prior image with the applicable Compose files. If private health or signed validation fails, leave the bridge stopped and the tunnel on 404. Keep Architect revert under the operator's separate approval.
