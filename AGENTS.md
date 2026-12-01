# AGENTS.md/CLAUDE.md

This file provides guidance to AI coding agents. Note that AGENTS.md and CLAUDE.md are symlinked.

## Overview

`camera_module` is a standalone MADSci node module that exposes a USB/video camera as a REST service. It uses `opencv-python-headless` for capture and `pyzbar` for barcode decoding. The node registers with MADSci, manages a resource template ("capture deck slot"), and exposes two actions: `take_picture` and `read_barcode`.

## Source Layout

```
src/
  camera_rest_node.py   # CameraNode (RestNode subclass) — MADSci integration, actions, state/startup handlers
  camera_interface.py   # CameraInterface — pure OpenCV/pyzbar logic, no MADSci dependency
  camera_simulation/    # Simulated cameras for simulation mode (CameraInterface subclasses)
    common.py           #   require_loopback, check_focus_arguments, SimulatedCamera base class
    static_camera.py    #   StaticImageCamera: bundled sim_test_image.jpg or a configured file
    isaac_camera.py     #   IsaacCamera: ZMQ client for PRISM's Isaac Sim camera handler
    sim_test_image.jpg  #   regenerate with scripts/make_sim_test_image.py
```

The two node modules sit directly in `src/`; `camera_simulation` is the only package. `[tool.pdm.build]` in `pyproject.toml` lists all three, because with a package present pdm-backend would otherwise leave the top-level modules out of the wheel. The entry point is `python -m camera_rest_node`.

## Key Architecture Points

- **`CameraNode`** inherits from `madsci.node_module.rest_node_module.RestNode`. It owns `startup_handler` (called on init/re-init) and `state_handler` (polled periodically to update node status).
- **`CameraInterface`** holds a `threading.Lock` to serialize camera access. The camera is opened/closed per operation (not kept open). `pyzbar` import is wrapped in a try/except — if the native `libzbar0` library is missing, barcode reading raises `ImportError` at call time rather than at import.
- **Resource template**: On startup, the node registers a `Slot` resource template (`camera_capture_deck_slot`) via `resource_client`, then instantiates it per node name. This is required for MADSci resource tracking.
- **Focus control**: `_adjust_focus_settings_unlocked` must only be called while `camera_lock` is held. After a focus change it discards 30 frames to stabilize; otherwise 5 frames for startup.
- **`camera_address`**: Accepts `int` (device index, Windows) or `str` (device path, Linux/Mac, e.g. `/dev/video0`). A field validator on `CameraNodeConfig` coerces numeric strings to int.

### Simulation mode (off by default)

- `simulation: true` (`NODE_SIMULATION`) makes `startup_handler` build a simulated camera instead of a `CameraInterface`: an `IsaacCamera` when `isaac_camera_url` is set, otherwise a `StaticImageCamera` (`simulation_image`, or the bundled image). No camera device is ever opened; `SimulatedCamera._open_camera` raises.
- The simulated cameras subclass `CameraInterface`, so `read_barcode` and both actions run the real code. Keep action names, arguments and return types identical to the real node so workflows do not change.
- `CameraNodeConfig` refuses contradictions when it loads (simulation settings without `simulation`, an image together with an Isaac URL, an identity without a URL, a missing image, a non-loopback URL).
- The Isaac link speaks PRISM's protocol: DEALER identity `env_0.<node_name>` (or `isaac_camera_identity`), `get_status` and `take_picture`, `_req_id` echoed by the ROUTER and checked so late replies are dropped. The reply carries a path on Isaac's disk, so the node must run on the Isaac host. pyzmq comes from the `[isaac]` extra.
- `shutdown_handler` closes the Isaac link so a reset can reconnect under the same identity (the ROUTER refuses a duplicate identity).
- Without a resource manager, MADSci 0.8.0 fails a second `init_template` for the same name in one process ("'Slot' object has no attribute 'version'"), so a reset in local-only mode logs that error. The node tests reset `ResourceClient.local_templates` for this reason.

## Development Commands

Uses `just` + `pdm` (with `uv` as backend). Devbox provides a reproducible shell (Python 3.12, pdm, uv, ruff, just).

```bash
just init      # pdm install -G:all + pre-commit install
just checks    # ruff lint + format via pre-commit (runs twice to verify fixes applied)
just dcb       # docker compose build
just test      # pytest: simulation tests that need no camera, manager or network (tests/test_node.ipynb is a manual notebook for real hardware)
```

Direct run (after `pip install .` or `just init`):
```bash
python -m camera_rest_node --host 127.0.0.1 --port 2000
```

Node configuration is driven by `settings.yaml` (MADSci settings discovery walks up from the working directory).

## Linting

Ruff with a broad rule set (see `ruff.toml`). Notable ignores: `E501` (line length), `ANN401` (Any types), `COM812`. Tests may use `S101` (assert). Line length is 88, double quotes, spaces.

## Docker

```bash
docker compose up          # runs using ghcr.io/ad-sdl/camera_module
docker compose build       # or: just dcb
```

The container runs `privileged: true` with `network_mode: host` so it can access `/dev/video*`. User in the container is added to the `video` group. `USER_ID`/`GROUP_ID` build args control file ownership. The `settings.yaml` and `.madsci/` directory are volume-mounted.

Base image: `ghcr.io/ad-sdl/madsci`. Package is installed with `uv pip install -e` inside the MADSci venv (`$MADSCI_VENV`).

## Platform Notes

- On Linux/Mac, install `libzbar0` (apt) or `zbar` (brew) for barcode support; the Docker image installs this automatically.
- Camera address on Linux is typically `/dev/video0` (string); on Windows use an integer index.
