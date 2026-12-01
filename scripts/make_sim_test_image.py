"""Regenerate src/camera_simulation/sim_test_image.jpg, the picture simulation mode returns by default.

It is a drawing, not a photo: a 96-well plate in a white holder on a grey cart top, seen from above, with a few
coloured wells and a label saying it is simulated. 640x480, the size a UVC webcam gives OpenCV when the node does
not ask for another one. The output is deterministic, so rerunning this gives the same picture.

    python scripts/make_sim_test_image.py
"""

from pathlib import Path

import cv2
import numpy as np

OUT = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "camera_simulation"
    / "sim_test_image.jpg"
)
WIDTH, HEIGHT = 640, 480

# A few filled wells (row, column) -> BGR colour, so colour handling can be checked by eye.
FILLED = {
    (0, 0): (40, 40, 200),
    (0, 1): (200, 60, 40),
    (0, 2): (40, 200, 230),
    (0, 3): (40, 40, 40),
    (1, 0): (120, 50, 160),
    (1, 1): (60, 160, 60),
}


def main() -> None:
    """Draw the picture and write it as a JPEG."""
    img = np.full((HEIGHT, WIDTH, 3), (128, 128, 128), np.uint8)
    cv2.rectangle(img, (110, 70), (530, 410), (235, 235, 235), -1)
    cv2.rectangle(img, (140, 100), (500, 380), (250, 250, 250), -1)
    cv2.rectangle(img, (140, 100), (500, 380), (90, 90, 90), 2)
    x0, y0, pitch = 172, 128, 28
    for row in range(8):
        for col in range(12):
            centre = (x0 + col * pitch, y0 + row * pitch)
            colour = FILLED.get((row, col), (225, 225, 225))
            cv2.circle(img, centre, 11, colour, -1, cv2.LINE_AA)
            cv2.circle(img, centre, 11, (150, 150, 150), 1, cv2.LINE_AA)
    cv2.putText(
        img,
        "A1",
        (144, 122),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.35,
        (60, 60, 60),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        img,
        "camera_module simulation",
        (16, 34),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        img,
        "static test image",
        (16, 460),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    if not cv2.imwrite(str(OUT), img, [cv2.IMWRITE_JPEG_QUALITY, 90]):
        raise RuntimeError(f"could not write {OUT}")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")  # noqa: T201


if __name__ == "__main__":
    main()
