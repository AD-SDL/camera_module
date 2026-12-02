"""Shared fixtures. Every test runs with no camera, no MADSci manager and no network.

- ``cv2.VideoCapture`` fails the test if anything calls it, so simulation mode is proven never to open a device.
- The working directory is a fresh temp directory, so MADSci's settings discovery finds no settings or .env files.
- ``NODE_*`` and ``*_SERVER_URL`` variables are removed, so no client is pointed at a manager.
"""

import os
from pathlib import Path
from typing import Any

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
