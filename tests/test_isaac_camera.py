"""IsaacCamera against a fake Isaac camera handler on 127.0.0.1 that speaks PRISM's protocol."""

import sys
import tempfile
import time
from pathlib import Path

import cv2
import pytest

from camera_simulation import IsaacCamera

pytest.importorskip("zmq")


@pytest.fixture
def camera(isaac_server: "object") -> IsaacCamera:
    """A camera linked to the fake server as env_0.camera_1, with a short timeout."""
    cam = IsaacCamera(isaac_server.url, "env_0.camera_1", timeout_s=5.0)
    yield cam
    cam.close()


def test_take_picture_copies_the_isaac_jpeg(
    camera: IsaacCamera, isaac_server: "object"
) -> None:
    """The picture is a byte copy of Isaac's JPEG, in a new file in the temp directory."""
    assert camera.test_connection() is True
    picture = camera.take_picture()
    try:
        source = isaac_server.written[-1]
        assert picture != source
        assert picture.suffix == ".jpg"
        assert picture.parent == Path(tempfile.gettempdir())
        assert picture.read_bytes() == source.read_bytes()
    finally:
        picture.unlink(missing_ok=True)
    request = isaac_server.requests[-1]
    assert request["identity"] == "env_0.camera_1"
    assert request["action"] == "take_picture"
    assert request["timeout_s"] == 3.0  # the handler gives up 2 s before the client
    assert request["_req_id"].startswith("env_0.camera_1:")


def test_isaac_error_reply_fails_the_picture(
    camera: IsaacCamera, isaac_server: "object"
) -> None:
    """An error from the handler becomes an exception carrying its message."""
    isaac_server.reply_hook = lambda _request: {
        "status": "error",
        "message": "camera busy",
    }
    with pytest.raises(RuntimeError, match="camera busy"):
        camera.take_picture()


def test_picture_not_on_this_host_is_explained(
    camera: IsaacCamera, isaac_server: "object"
) -> None:
    """If Isaac's file is not on this host, the error says the node must run next to Isaac Sim."""
    isaac_server.reply_hook = lambda _request: {
        "status": "success",
        "image_path": "/nonexistent/simlab/images/camera_1.jpg",
    }
    with pytest.raises(FileNotFoundError, match="same host as Isaac Sim"):
        camera.take_picture()


def test_non_jpeg_picture_is_converted(
    camera: IsaacCamera, isaac_server: "object", png_image: Path
) -> None:
    """A PNG from the handler is re-encoded, so the result is always a JPEG."""
    isaac_server.reply_hook = lambda _request: {
        "status": "success",
        "image_path": str(png_image),
    }
    picture = camera.take_picture()
    try:
        assert picture.read_bytes().startswith(b"\xff\xd8\xff")
        assert cv2.imread(str(picture)).shape == (240, 320, 3)
    finally:
        picture.unlink(missing_ok=True)


def test_late_reply_is_not_taken_for_the_next_answer(isaac_server: "object") -> None:
    """After a timeout, the late reply is dropped and the next picture gets its own answer."""
    camera = IsaacCamera(isaac_server.url, "env_0.camera_1", timeout_s=0.5)
    try:
        isaac_server.delay_s = 1.0
        with pytest.raises(TimeoutError, match="did not answer take_picture"):
            camera.take_picture()
        isaac_server.delay_s = 0.0
        # Wait until the late reply to the first request is waiting on the socket.
        time.sleep(0.8)
        picture = camera.take_picture()
        try:
            assert picture.read_bytes() == isaac_server.written[-1].read_bytes()
            assert len(isaac_server.written) == 2
        finally:
            picture.unlink(missing_ok=True)
    finally:
        camera.close()


def test_wrong_identity_is_reported_as_not_answering(isaac_server: "object") -> None:
    """A camera name the handler does not know gives a failed connection test and a clear error."""
    camera = IsaacCamera(isaac_server.url, "env_0.camera_9", timeout_s=2.0)
    try:
        assert camera.test_connection() is False
        with pytest.raises(RuntimeError, match="No handler registered"):
            camera.take_picture()
    finally:
        camera.close()


def test_no_server_means_not_connected() -> None:
    """With nothing listening, the connection test fails within its timeout."""
    import zmq  # noqa: PLC0415

    context = zmq.Context()
    probe = context.socket(zmq.ROUTER)
    port = probe.bind_to_random_port("tcp://127.0.0.1")
    probe.close()
    context.term()
    camera = IsaacCamera(f"tcp://127.0.0.1:{port}", "env_0.camera_1", timeout_s=0.5)
    try:
        start = time.monotonic()
        assert camera.test_connection() is False
        assert time.monotonic() - start < 2.0
    finally:
        camera.close()


def test_focus_out_of_range_is_refused_before_asking_isaac(
    camera: IsaacCamera, isaac_server: "object"
) -> None:
    """The focus check runs first, so Isaac is not asked to render."""
    with pytest.raises(ValueError, match="between 0 and 255"):
        camera.take_picture(focus=999)
    assert "take_picture" not in isaac_server.actions()


def test_settings_are_checked_before_any_socket() -> None:
    """A non-loopback address, an empty identity or a bad timeout is refused at construction."""
    with pytest.raises(ValueError, match="refused"):
        IsaacCamera("tcp://192.0.2.10:5555", "env_0.camera_1")
    with pytest.raises(ValueError, match="identity"):
        IsaacCamera("tcp://127.0.0.1:5555", "")
    with pytest.raises(ValueError, match="positive"):
        IsaacCamera("tcp://127.0.0.1:5555", "env_0.camera_1", timeout_s=0)


def test_missing_pyzmq_names_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without pyzmq the error says which extra to install."""
    monkeypatch.setitem(sys.modules, "zmq", None)
    with pytest.raises(ImportError, match=r"camera_module\[isaac\]"):
        IsaacCamera("tcp://127.0.0.1:5555", "env_0.camera_1")


def test_closed_camera_reports_disconnected(camera: IsaacCamera) -> None:
    """After close, the connection test fails instead of raising."""
    camera.close()
    assert camera.test_connection() is False
