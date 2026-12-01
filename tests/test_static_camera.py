"""StaticImageCamera: the picture simulation mode returns when there is no Isaac link."""

import tempfile
from pathlib import Path

import cv2
import numpy as np
import pytest

import camera_interface
from camera_interface import CameraInterface
from camera_simulation import BUNDLED_TEST_IMAGE, StaticImageCamera

JPEG_MAGIC = b"\xff\xd8\xff"


def test_bundled_image_is_a_640x480_jpeg() -> None:
    """The bundled image ships with the package and has a webcam's default size."""
    assert BUNDLED_TEST_IMAGE.read_bytes().startswith(JPEG_MAGIC)
    assert cv2.imread(str(BUNDLED_TEST_IMAGE)).shape == (480, 640, 3)


def test_take_picture_returns_a_new_jpeg_in_the_temp_directory() -> None:
    """Each picture is a fresh .jpg in the temp directory, like the real camera's, never the source file."""
    camera = StaticImageCamera()
    first = camera.take_picture()
    second = camera.take_picture()
    try:
        assert isinstance(first, Path)
        assert first != second
        assert first.suffix == ".jpg"
        assert first.parent == Path(tempfile.gettempdir())
        assert first != BUNDLED_TEST_IMAGE
        assert first.read_bytes().startswith(JPEG_MAGIC)
        picture = cv2.imread(str(first))
        source = cv2.imread(str(BUNDLED_TEST_IMAGE))
        assert picture.shape == source.shape
        assert np.abs(picture.astype(int) - source.astype(int)).mean() < 2.0
    finally:
        first.unlink(missing_ok=True)
        second.unlink(missing_ok=True)


def test_configured_png_comes_back_as_jpeg(png_image: Path) -> None:
    """A configured image in another format is written as JPEG, as the real camera writes frames."""
    camera = StaticImageCamera(png_image)
    picture = camera.take_picture()
    try:
        assert picture.read_bytes().startswith(JPEG_MAGIC)
        assert cv2.imread(str(picture)).shape == (240, 320, 3)
    finally:
        picture.unlink(missing_ok=True)


def test_image_is_read_again_for_each_picture(png_image: Path) -> None:
    """Replacing the file between pictures changes the next picture."""
    camera = StaticImageCamera(png_image)
    before = camera.take_picture()
    cv2.imwrite(str(png_image), np.zeros((240, 320, 3), np.uint8))
    after = camera.take_picture()
    try:
        assert cv2.imread(str(before)).mean() > 100
        assert cv2.imread(str(after)).mean() < 5
    finally:
        before.unlink(missing_ok=True)
        after.unlink(missing_ok=True)


def test_missing_or_unreadable_image_is_refused(tmp_path: Path) -> None:
    """A missing file or a file OpenCV cannot decode stops the camera from being created."""
    with pytest.raises(ValueError, match="missing or is not an image"):
        StaticImageCamera(tmp_path / "missing.jpg")
    not_an_image = tmp_path / "notes.jpg"
    not_an_image.write_text("not a picture")
    with pytest.raises(ValueError, match="missing or is not an image"):
        StaticImageCamera(not_an_image)


def test_image_removed_after_startup(png_image: Path) -> None:
    """If the file disappears, the camera reports disconnected and take_picture fails."""
    camera = StaticImageCamera(png_image)
    assert camera.test_connection() is True
    png_image.unlink()
    assert camera.test_connection() is False
    with pytest.raises(Exception, match="Unable to read the simulation image"):
        camera.take_picture()


def test_focus_out_of_range_fails_like_the_real_camera() -> None:
    """take_picture refuses focus=300 without autofocus, and accepts focus values it then ignores."""
    camera = StaticImageCamera()
    with pytest.raises(ValueError, match="between 0 and 255"):
        camera.take_picture(focus=300)
    picture = camera.take_picture(focus=120, autofocus=False)
    picture.unlink(missing_ok=True)


def test_never_opens_a_device() -> None:
    """The simulated camera is a CameraInterface whose device opener refuses to run."""
    camera = StaticImageCamera()
    assert isinstance(camera, CameraInterface)
    with pytest.raises(RuntimeError, match="never opens a camera device"):
        camera._open_camera()


def test_read_barcode_runs_the_real_decoding_on_the_simulated_picture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """read_barcode is inherited, so it decodes the simulated picture exactly as it would a real one."""
    seen = []

    class FakeBarcode:
        data = b"PLATE-0001"

    def fake_decode(image: np.ndarray) -> list:
        seen.append(image.shape)
        return [FakeBarcode()]

    monkeypatch.setattr(camera_interface, "decode", fake_decode)
    barcode, picture = StaticImageCamera().read_barcode()
    try:
        assert barcode == "PLATE-0001"
        assert seen == [(480, 640, 3)]
        assert picture.read_bytes().startswith(JPEG_MAGIC)
    finally:
        picture.unlink(missing_ok=True)

    monkeypatch.setattr(camera_interface, "decode", lambda _image: [])
    barcode, picture = StaticImageCamera().read_barcode()
    picture.unlink(missing_ok=True)
    assert barcode == ""
