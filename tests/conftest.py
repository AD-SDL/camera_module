"""Shared fixtures. Every test runs with no camera, no MADSci manager and no network.

- ``cv2.VideoCapture`` fails the test if anything calls it, so simulation mode is proven never to open a device.
- The working directory is a fresh temp directory, so MADSci's settings discovery finds no settings or .env files.
- ``NODE_*`` and ``*_SERVER_URL`` variables are removed, so no client is pointed at a manager.
"""

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable, Optional

import cv2
import numpy as np
import pytest


@pytest.fixture(autouse=True)
def no_camera_no_manager(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate the test from camera devices, settings files and manager URLs."""

    def refuse_device(*args: Any, **kwargs: Any) -> None:
        raise AssertionError(f"a test tried to open a camera device: {args} {kwargs}")

    monkeypatch.setattr(cv2, "VideoCapture", refuse_device)
    for key in list(os.environ):
        if key.startswith("NODE_") or key.upper().endswith("_SERVER_URL"):
            monkeypatch.delenv(key)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".madsci").mkdir()  # stops MADSci's settings walk-up here
    monkeypatch.chdir(work)


@pytest.fixture
def png_image(tmp_path: Path) -> Path:
    """A 320x240 PNG with a red square, for checks that the output is re-encoded as JPEG."""
    image = np.full((240, 320, 3), 255, np.uint8)
    cv2.rectangle(image, (100, 60), (220, 180), (0, 0, 255), -1)
    path = tmp_path / "plate.png"
    assert cv2.imwrite(str(path), image)
    return path


class FakeIsaacCameraServer:
    """A stand-in for PRISM's ROUTER and camera handler, on 127.0.0.1 and in this process.

    It speaks PRISM's protocol (``zmq_router_server.py`` and ``zmq_camera_server.py``, rpl-sim branch): frames
    ``[identity, b"", json]``, ``_req_id`` echoed, ``get_status`` and ``take_picture`` handled for one identity,
    ``No handler registered`` for any other. ``take_picture`` writes a JPEG into ``image_dir`` and replies with
    its path. ``reply_hook`` can replace the reply to ``take_picture`` for failure tests.
    """

    def __init__(self, identity: str, image_dir: Path) -> None:
        """Bind to a free loopback port and start answering in a thread."""
        import zmq  # noqa: PLC0415

        self.identity = identity
        self.image_dir = image_dir
        self.requests: list[dict[str, Any]] = []
        self.written: list[Path] = []
        self.reply_hook: Optional[
            Callable[[dict[str, Any]], Optional[dict[str, Any]]]
        ] = None
        self.delay_s = 0.0
        self._context = zmq.Context()
        self._socket = self._context.socket(zmq.ROUTER)
        self._socket.setsockopt(zmq.LINGER, 0)
        port = self._socket.bind_to_random_port("tcp://127.0.0.1")
        self.url = f"tcp://127.0.0.1:{port}"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _picture(self) -> dict[str, Any]:
        image = np.zeros((108, 192, 3), np.uint8)
        image[:, :, 1] = 200
        path = self.image_dir / f"camera_{len(self.written):04d}.jpg"
        cv2.imwrite(str(path), image)
        self.written.append(path)
        return {
            "status": "success",
            "message": "picture taken",
            "image_path": str(path),
            "width": 192,
            "height": 108,
        }

    def _handle(self, identity: str, request: dict[str, Any]) -> dict[str, Any]:
        if identity != self.identity:
            return {
                "status": "error",
                "message": f"No handler registered for identity: {identity}",
            }
        action = request.get("action")
        if action == "get_status":
            return {
                "status": "success",
                "message": "status retrieved",
                "ready": True,
                "busy": False,
            }
        if action == "take_picture":
            if self.delay_s:
                self._stop.wait(self.delay_s)
            if self.reply_hook is not None:
                reply = self.reply_hook(request)
                if reply is not None:
                    return reply
            return self._picture()
        return {"status": "error", "message": f"Unknown action: {action}"}

    def _serve(self) -> None:
        while not self._stop.is_set():
            if not self._socket.poll(50):
                continue
            identity, empty, message = self._socket.recv_multipart()
            request = json.loads(message.decode())
            self.requests.append({"identity": identity.decode(), **request})
            reply = self._handle(identity.decode(), request)
            if "_req_id" in request:
                reply = {**reply, "_req_id": request["_req_id"]}
            self._socket.send_multipart([identity, empty, json.dumps(reply).encode()])

    def actions(self) -> list[str]:
        """The actions received so far, in order."""
        return [request.get("action") for request in self.requests]

    def stop(self) -> None:
        """Stop the thread and close the socket."""
        self._stop.set()
        self._thread.join(timeout=5)
        self._socket.close()
        self._context.term()


@pytest.fixture
def isaac_server(tmp_path: Path) -> FakeIsaacCameraServer:
    """A fake Isaac camera handler for the identity ``env_0.camera_1``."""
    pytest.importorskip("zmq")
    image_dir = tmp_path / "isaac_images"
    image_dir.mkdir()
    server = FakeIsaacCameraServer("env_0.camera_1", image_dir)
    yield server
    server.stop()
