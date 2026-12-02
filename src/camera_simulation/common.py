"""Pieces shared by the simulated cameras: the focus check and the base class."""

import tempfile
from pathlib import Path
from typing import Optional

from camera_interface import CameraInterface

BUNDLED_TEST_IMAGE = Path(__file__).resolve().parent / "sim_test_image.jpg"
"""The picture simulation mode returns when ``simulation_image`` is not set."""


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
