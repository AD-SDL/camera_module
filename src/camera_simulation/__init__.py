"""Simulation mode for the camera node (off by default).

With ``simulation: true`` the node never opens a camera device. ``take_picture`` returns either:

- a static image: the bundled ``sim_test_image.jpg``, or the file named by ``simulation_image``
  (``StaticImageCamera``), or
- a picture rendered by Isaac Sim, when ``isaac_camera_url`` is set (``IsaacCamera``). The node asks the Isaac
  camera handler of PRISM (``slcore/robots/camera/zmq_camera_server.py``) over a ZMQ link on this machine; the
  handler renders the camera prim, writes a JPEG on local disk and replies with its path. The node must therefore
  run on the same host as Isaac Sim. Only loopback addresses are accepted.

Both classes subclass ``CameraInterface``, so ``read_barcode`` and the node's actions run the same code as with a
real camera, and the action results (a fresh ``.jpg`` in the temp directory) look the same.

pyzmq is imported only when an ``IsaacCamera`` is created, so the static mode needs nothing extra.
"""

from camera_simulation.common import (
    BUNDLED_TEST_IMAGE,
    SimulatedCamera,
    check_focus_arguments,
    require_loopback,
)
from camera_simulation.isaac_camera import IsaacCamera
from camera_simulation.static_camera import StaticImageCamera

__all__ = [
    "BUNDLED_TEST_IMAGE",
    "IsaacCamera",
    "SimulatedCamera",
    "StaticImageCamera",
    "check_focus_arguments",
    "require_loopback",
]
