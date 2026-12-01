"""Simulated camera that returns the same image every time."""

from pathlib import Path
from typing import Optional, Union

import cv2
import numpy as np

from camera_simulation.common import BUNDLED_TEST_IMAGE, SimulatedCamera


class StaticImageCamera(SimulatedCamera):
    """Returns a copy of one image file for every picture.

    The file is read again for each picture, so a test harness can swap it between pictures. The copy is
    written by ``cv2.imwrite`` to a new ``.jpg`` in the temp directory, as the real camera writes its frames.
    """

    source = "static_image"

    def __init__(self, image_path: Optional[Union[str, Path]] = None) -> None:
        """Use ``image_path``, or the bundled test image when it is None.

        Raises:
            ValueError: if the file is missing or OpenCV cannot read it as an image.
        """
        super().__init__()
        self.image_path = (
            Path(image_path).expanduser().resolve()
            if image_path
            else BUNDLED_TEST_IMAGE
        )
        if self._read() is None:
            raise ValueError(
                f"Simulation image {self.image_path} is missing or is not an image OpenCV can read"
            )

    def _read(self) -> Optional[np.ndarray]:
        """The decoded image, or None if it cannot be read."""
        if not self.image_path.is_file():
            return None
        return cv2.imread(str(self.image_path))

    def describe(self) -> str:
        """Name the image file."""
        return f"static image {self.image_path}"

    def test_connection(self) -> bool:
        """True while the image file exists."""
        with self.camera_lock:
            return self.image_path.is_file()

    def _capture(self) -> Path:
        """Write the image to a new JPEG and return its path."""
        frame = self._read()
        if frame is None:
            raise Exception(f"Unable to read the simulation image {self.image_path}")
        picture = self._new_picture_path()
        if not cv2.imwrite(str(picture), frame):
            picture.unlink(missing_ok=True)
            raise Exception(f"Unable to write the simulated picture to {picture}")
        return picture
