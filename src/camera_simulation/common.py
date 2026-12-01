"""Pieces shared by the simulated cameras: the loopback check, the focus check and the base class."""

import ipaddress
import socket
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from camera_interface import CameraInterface

BUNDLED_TEST_IMAGE = Path(__file__).resolve().parent / "sim_test_image.jpg"
"""The picture simulation mode returns when neither ``simulation_image`` nor ``isaac_camera_url`` is set."""


def require_loopback(url: str) -> str:
    """Return ``url`` if it is ``tcp://<loopback address>:<port>``, else raise ValueError.

    Accepts 127.0.0.0/8 and ::1 literals, and ``localhost`` only when every address it resolves to is loopback.
    """
    parsed = urlparse(str(url))
    try:
        port = parsed.port
    except ValueError:
        port = None
    if parsed.scheme != "tcp" or not parsed.hostname or not port:
        raise ValueError(
            f"Isaac camera URL {url!r} refused: expected tcp://127.0.0.1:<port>"
        )
    host = parsed.hostname
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        if host != "localhost":
            raise ValueError(
                f"Isaac camera URL {url!r} refused: the host must be a loopback address"
            ) from None
        addresses = {
            ipaddress.ip_address(info[4][0].split("%")[0])
            for info in socket.getaddrinfo(host, port)
        }
    if not addresses or not all(address.is_loopback for address in addresses):
        raise ValueError(
            f"Isaac camera URL {url!r} refused: not loopback ({sorted(map(str, addresses))})"
        )
    return url


def check_focus_arguments(focus: Optional[int], autofocus: Optional[bool]) -> None:
    """Refuse the focus values the real camera refuses, so a workflow fails the same way in simulation.

    Mirrors ``CameraInterface._adjust_focus_settings_unlocked``: a focus outside 0 to 255 is an error unless
    autofocus is on. A simulated camera has no focus, so valid values are accepted and ignored.
    """
    if not autofocus and focus is not None and (focus < 0 or focus > 255):
        raise ValueError("Focus value must be between 0 and 255.")


class SimulatedCamera(CameraInterface):
    """``CameraInterface`` with no camera device behind it. Subclasses supply the picture."""

    source = "simulation"
    """Short name of where pictures come from; the node reports it in its state."""

    def __init__(self) -> None:
        """Set up the lock and attributes of ``CameraInterface`` without naming a device."""
        super().__init__(camera_address=f"simulation:{self.source}")

    def _open_camera(self) -> None:
        """Never open a device in simulation, even if inherited code asks for one."""
        raise RuntimeError("Simulation mode never opens a camera device")

    def describe(self) -> str:
        """One line saying where pictures come from, for logs and errors."""
        return self.source

    def take_picture(
        self, focus: Optional[int] = None, autofocus: Optional[bool] = None
    ) -> Path:
        """Return a new JPEG in the temp directory, like ``CameraInterface.take_picture``."""
        check_focus_arguments(focus, autofocus)
        with self.camera_lock:
            return self._capture()

    def _capture(self) -> Path:
        """Produce one picture file. Called with ``camera_lock`` held."""
        raise NotImplementedError

    @staticmethod
    def _new_picture_path() -> Path:
        """A fresh, empty ``.jpg`` file in the temp directory, made the way the real camera makes it."""
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temp_file:
            return Path(temp_file.name)
