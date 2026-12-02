"""Simulation mode for the camera node (off by default).

With ``simulation: true`` the node never opens a camera device. ``take_picture`` returns a static image: the bundled
``sim_test_image.jpg``, or the file named by ``simulation_image`` (``StaticImageCamera``).

``StaticImageCamera`` subclasses ``CameraInterface``, so ``read_barcode`` and the node's actions run the same code as
with a real camera, and the action results (a fresh ``.jpg`` in the temp directory) look the same.
"""

from camera_simulation.common import (
    BUNDLED_TEST_IMAGE,
    SimulatedCamera,
    check_focus_arguments,
)
from camera_simulation.static_camera import StaticImageCamera

__all__ = [
    "BUNDLED_TEST_IMAGE",
    "SimulatedCamera",
    "StaticImageCamera",
    "check_focus_arguments",
]
