# Provenance and dependency licensing

Project code, media generators, test fixtures, flow worksheet, documentation and visual assets were authored for this project with AI assistance. The upstream commit recorded in [Stage 00](UPSTREAM_AUDIT.md) was used to inventory functionality. Implementation tasks used the audit and public protocol or provider specifications. Upstream files and exports were kept outside the workspace. This record provides engineering traceability and does not attest to a legal clean-room process.

| Component | Origin |
| --- | --- |
| AudioHook core and request verification | Genesys [protocol reference](https://developer.genesys.cloud/devapps/audiohook/protocol-reference), [profile](https://yeticms-api.genesys.cloud/assets/gc-dev-center/devapps/audiohook/security.md), and IETF draft 11. Original Python implementation and synthetic tests. |
| Provider transports | Official provider documentation linked in [Provider capabilities](PROVIDER_CAPABILITIES.md). Original typed adapters and fixtures. |
| Media and queue | ITU-T G.711 and python-soxr APIs for band-limited streaming. Original codec logic and pacing, with native library resampler. |
| Tools | Genesys official Developer Center and MCP specifications linked in [Tool integrations](TOOL_INTEGRATIONS.md). |
| Deploy and release | Docker and Cloudflare public docs, project-authored container and release tooling. |

The exact package and wheel hashes are in `requirements.lock` and `uv.lock`. The [dependency license inventory](DEPENDENCY_LICENSES.json) records installed runtime and developer package metadata plus wheel notices where populated. Binary dependencies can ship separate notices, notably NumPy/OpenBLAS and python-soxr's bundled libsoxr. Review the exact built-image notices and redistribution terms before distributing an image. The Docker official Python base includes CPython and Debian packages and has separate upstream licenses. [Python image sources](https://github.com/docker-library/python) · [NumPy license](https://github.com/numpy/numpy/blob/main/LICENSE.txt) · [python-soxr source](https://github.com/dofuuz/python-soxr)

The owner approved Apache-2.0 for project-authored material and the attribution in `NOTICE`. The GitHub alpha distributes project source. Users build the image from the pinned base and install locked dependencies locally. Third-party material retains its applicable license and notices.
