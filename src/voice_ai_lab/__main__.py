"""Process entry point. Configuration and error diagnostics contain no call content."""

import argparse
import asyncio
import json
import logging
import re
import signal
from functools import partial
from pathlib import Path

from .configuration import RuntimeConfig, load_config, resolve_session_inputs


def checked_config(path: Path) -> RuntimeConfig:
    try:
        settings = load_config(path)
    except (OSError, ValueError) as error:
        code = str(error)
        if not re.fullmatch(r"[a-z][a-z0-9_]{2,63}", code):
            code = "invalid_configuration_file"
        logging.error(json.dumps({"event": "configuration_invalid", "reason": code}))
        raise
    logging.info(json.dumps({
        "event": "configuration_valid", "mode": settings.mode,
        "default_profile": settings.default_profile or None,
        "available_profiles": sorted(settings.profiles.keys() - settings.unavailable_profiles),
        "unavailable_profiles": sorted(settings.unavailable_profiles),
    }))
    return settings


async def serve(args: argparse.Namespace) -> None:
    from .audiohook import AudioHookServer, SessionLimits
    from .security import IngressConfig

    settings = checked_config(args.config)
    if settings.mode != "local_fake" and not args.enable_external:
        raise ValueError("external_mode_requires_explicit_enable")
    if settings.mode == "local_fake" and args.bind not in {"127.0.0.1", "::1"} and not args.container_local:
        raise ValueError("local_mode_requires_loopback")
    if settings.mode == "local_fake":
        from .fake import LocalFakeProvider

        def factory(vendor: str, model: str) -> LocalFakeProvider:
            return LocalFakeProvider()
    else:
        from .providers import create_provider

        factory = partial(create_provider, configured=bool(settings.profiles))
    registry = None
    if any(item.get("enabled") for item in settings.tools.values()):
        from .integrations import ToolError, build_registry

        try:
            registry = await build_registry(settings.tools)
        except ToolError as error:
            logging.error(json.dumps({"event": "tool_registry_unavailable", "reason": error.code}))
            raise
    registered_tools = {item.name for item in registry.specs} if registry is not None else set()
    if any(set(profile.options["tools"]) - registered_tools for name, profile in settings.profiles.items()
           if name not in settings.unavailable_profiles):
        logging.error('{"event":"configuration_invalid","reason":"profile_tool_not_registered"}')
        raise ValueError("profile_tool_not_registered")
    ingress = IngressConfig(
        settings.authority, settings.organization_id, settings.api_key, settings.signing_secret,
        settings.route_profiles, settings.probe_paths,
        max_live_sessions=1 if settings.mode == "openai_dev" else 4,
    )
    bridge = AudioHookServer(
        ingress, factory, tools=registry,
        limits=SessionLimits(max_session_seconds=settings.max_session_seconds),
        input_resolver=partial(resolve_session_inputs, settings), enable_call_controls=settings.allow_call_controls,
        summary_enabled=settings.summaries_enabled, include_usage=settings.usage_enabled, debug=settings.debug,
    )
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGTERM, stopped.set)
    except NotImplementedError:
        signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(stopped.set))
    await bridge.serve(args.bind, args.port)
    logging.info(json.dumps({"event": "service_started", "mode": settings.mode}))
    try:
        await stopped.wait()
    finally:
        await asyncio.wait_for(bridge.shutdown(), timeout=20)
        if registry is not None and hasattr(registry, "aclose"):
            await registry.aclose()
        logging.info(json.dumps({"event": "service_stopped", "counters": dict(bridge.metrics)}))


def main() -> int:
    parser = argparse.ArgumentParser(description="Genesys Voice AI Lab")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", default=8080, type=int)
    parser.add_argument("--check-config", action="store_true")
    parser.add_argument("--enable-external", action="store_true")
    parser.add_argument("--container-local", action="store_true", help="Use only on the egress-disabled Compose network.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for logger in ("httpx", "httpcore", "websockets"):
        logging.getLogger(logger).setLevel(logging.CRITICAL)
    try:
        if args.check_config:
            checked_config(args.config)
        else:
            asyncio.run(serve(args))
    except KeyboardInterrupt:
        return 0
    except Exception:
        logging.error('{"event":"startup_or_shutdown_failed"}')
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
