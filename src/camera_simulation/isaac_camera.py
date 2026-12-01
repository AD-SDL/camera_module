"""Simulated camera that asks Isaac Sim for a rendered picture over a loopback ZMQ link.

The other end is the camera handler of PRISM (``slcore/robots/camera/zmq_camera_server.py``, rpl-sim branch)
behind PRISM's ROUTER socket (``slcore/robots/common/zmq_router_server.py``). The protocol is PRISM's:

- This client is a DEALER whose identity is the handler's name, for example ``env_0.camera_1``. It sends
  ``[b"", json]`` and receives ``[b"", json]``.
- ``{"action": "get_status"}`` answers ``{"status": "success", ...}`` while Isaac Sim is running.
- ``{"action": "take_picture", "timeout_s": t}`` renders the camera prim, writes a JPEG on Isaac's local disk
  and answers ``{"status": "success", "image_path": "/tmp/simlab/images/....jpg", ...}``, or
  ``{"status": "error", "message": ...}``. The handler gives up after ``t`` seconds.
- Each request carries ``_req_id``, which the ROUTER echoes. A reply with another id answers an earlier request
  that timed out, and is dropped, so a late reply is never taken for the answer to a later request.

The picture travels as a path, not as pixels: PRISM's ROUTER prints every reply, so an inline image would flood
its log. The node must therefore run on the same host as Isaac Sim.
"""

import contextlib
import itertools
import json
import shutil
import time
from pathlib import Path
from typing import Any

import cv2

from camera_simulation.common import SimulatedCamera, require_loopback

REQUEST_ID_KEY = "_req_id"
"""Request id field; the same key as PRISM's ``zmq_client_base.REQ_ID_KEY``."""


class IsaacCamera(SimulatedCamera):
    """Takes pictures by asking an Isaac Sim camera handler on this machine to render one."""

    source = "isaac"

    def __init__(self, url: str, identity: str, timeout_s: float = 30.0) -> None:
        """Connect a DEALER socket to ``url`` (loopback only) as ``identity``.

        Connecting does not wait for the server; ``test_connection`` shows whether it answers.

        Raises:
            ValueError: if the URL is not loopback, the identity is empty or the timeout is not positive.
            ImportError: if pyzmq is not installed.
        """
        super().__init__()
        self.url = require_loopback(url)
        if not identity:
            raise ValueError("The Isaac camera identity must not be empty")
        self.identity = identity
        self.timeout_s = float(timeout_s)
        if self.timeout_s <= 0:
            raise ValueError(
                f"The Isaac camera timeout must be positive, got {timeout_s!r}"
            )
        self.status_timeout_s = min(5.0, self.timeout_s)
        try:
            import zmq  # noqa: PLC0415  optional dependency, only needed for this mode
        except ImportError as error:
            raise ImportError(
                "isaac_camera_url needs pyzmq. Install it with: pip install 'camera_module[isaac]'"
            ) from error
        self._context = zmq.Context()
        self._socket = self._context.socket(zmq.DEALER)
        self._socket.setsockopt(zmq.LINGER, 0)
        self._socket.setsockopt_string(zmq.IDENTITY, self.identity)
        self._socket.connect(self.url)
        self._request_ids = itertools.count(1)

    def describe(self) -> str:
        """Name the Isaac camera and its address."""
        return f"Isaac Sim camera {self.identity} at {self.url}"

    def close(self) -> None:
        """Close the socket. The object cannot be used afterwards."""
        socket = getattr(self, "_socket", None)
        if socket is not None:
            socket.close()
            self._socket = None
        context = getattr(self, "_context", None)
        if context is not None:
            context.term()
            self._context = None

    def __del__(self) -> None:
        """Close the socket when the camera is dropped."""
        with contextlib.suppress(
            Exception
        ):  # nothing to do if the interpreter is shutting down
            self.close()

    def _request(self, command: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        """Send one command and return its reply. Call with ``camera_lock`` held.

        Raises:
            TimeoutError: if no reply to this command arrives within ``timeout_s``.
        """
        if self._socket is None:
            raise RuntimeError(f"{self.describe()} is closed")
        request_id = f"{self.identity}:{next(self._request_ids)}"
        payload = json.dumps({**command, REQUEST_ID_KEY: request_id}).encode()
        self._socket.send_multipart([b"", payload])
        deadline = time.monotonic() + timeout_s
        while True:
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0 or not self._socket.poll(remaining_ms):
                raise TimeoutError(
                    f"{self.describe()} did not answer {command.get('action')} within {timeout_s:g} s"
                )
            reply = json.loads(self._socket.recv_multipart()[-1].decode())
            if not isinstance(reply, dict):
                raise ValueError(
                    f"{self.describe()} sent a reply that is not an object: {reply!r}"
                )
            reply_id = reply.pop(REQUEST_ID_KEY, None)
            if reply_id is None or reply_id == request_id:
                return reply
            # A late reply to an earlier request that timed out. Drop it and keep waiting.

    def test_connection(self) -> bool:
        """True if the Isaac camera handler answers ``get_status`` with success."""
        with self.camera_lock:
            try:
                reply = self._request({"action": "get_status"}, self.status_timeout_s)
            except Exception:
                return False
            return reply.get("status") == "success"

    def _capture(self) -> Path:
        """Ask Isaac Sim for a picture and copy it to a new JPEG in the temp directory."""
        reply = self._request(
            # The handler gives up 2 s before this client does, so its error message gets here.
            {"action": "take_picture", "timeout_s": max(1.0, self.timeout_s - 2.0)},
            self.timeout_s,
        )
        if reply.get("status") != "success":
            raise RuntimeError(
                f"{self.describe()} could not take a picture: {reply.get('message', 'no message')}"
            )
        image_path = reply.get("image_path")
        source = Path(str(image_path)) if image_path else None
        if source is None or not source.is_file():
            raise FileNotFoundError(
                f"{self.describe()} wrote its picture to {image_path!r}, which is not a file on this host. "
                "The camera node must run on the same host as Isaac Sim, because the picture is passed as a "
                "path on local disk."
            )
        picture = self._new_picture_path()
        if source.suffix.lower() in (".jpg", ".jpeg"):
            # Copy the bytes: re-encoding would compress the JPEG a second time.
            shutil.copyfile(source, picture)
            return picture
        frame = cv2.imread(str(source))
        if frame is None or not cv2.imwrite(str(picture), frame):
            picture.unlink(missing_ok=True)
            raise Exception(f"Unable to convert the Isaac picture {source} to JPEG")
        return picture
