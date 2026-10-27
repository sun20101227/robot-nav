# RoboMaster SDK (vendored)

DJI RoboMaster Python SDK 0.1.1.68, Apache-2.0, copied from the official
[dji-sdk/RoboMaster-SDK](https://github.com/dji-sdk/RoboMaster-SDK) package.

Why vendored: PyPI only ships cp36–cp38 x86_64/Windows wheels, so the SDK cannot be installed on the
Orange Pi (aarch64, Python 3.12). This copy is pure Python except for one downstream dependency:

- `src/robomaster/media.py` is replaced with a stub. Upstream imports `libmedia_codec`, an x86_64-only
  extension used for H.264/Opus decoding. The base driver does not use the camera or audio, and every
  video/audio entry point now raises `NotImplementedError` with a clear message.

Everything else is unmodified upstream source. Install with `pip install --no-deps .`; the remaining
runtime dependencies are `numpy`, `netaddr` and `netifaces` (installed by the container image).
