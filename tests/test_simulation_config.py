"""Simulation settings: defaults, the loopback rule and the consistency checks that stop the node at startup."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from camera_rest_node import CameraNodeConfig
from camera_simulation import check_focus_arguments, require_loopback


def test_simulation_is_off_by_default() -> None:
    """A config with no simulation settings is the real camera, unchanged."""
    config = CameraNodeConfig()
    assert config.simulation is False
    assert config.simulation_image is None
    assert config.isaac_camera_url is None
    assert config.isaac_camera_identity is None
    assert config.isaac_camera_timeout_s == 30.0


def test_simulation_alone_is_valid() -> None:
    """simulation: true with nothing else uses the bundled test image."""
    assert CameraNodeConfig(simulation=True).simulation is True


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """NODE_SIMULATION and the Isaac settings are read like the other node settings."""
    monkeypatch.setenv("NODE_SIMULATION", "true")
    monkeypatch.setenv("NODE_ISAAC_CAMERA_URL", "tcp://127.0.0.1:5555")
    monkeypatch.setenv("NODE_ISAAC_CAMERA_IDENTITY", "env_0.camera_1")
    monkeypatch.setenv("NODE_ISAAC_CAMERA_TIMEOUT_S", "12.5")
    config = CameraNodeConfig()
    assert config.simulation is True
    assert config.isaac_camera_url == "tcp://127.0.0.1:5555"
    assert config.isaac_camera_identity == "env_0.camera_1"
    assert config.isaac_camera_timeout_s == 12.5


def test_empty_isaac_url_means_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty NODE_ISAAC_CAMERA_URL does not turn the Isaac link on, and does not need simulation."""
    monkeypatch.setenv("NODE_ISAAC_CAMERA_URL", "")
    assert CameraNodeConfig().isaac_camera_url is None


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"isaac_camera_url": "tcp://127.0.0.1:5555"}, "only work in simulation mode"),
        ({"simulation_image": "__FILE__"}, "only work in simulation mode"),
        ({"isaac_camera_identity": "env_0.camera_1"}, "only work in simulation mode"),
        (
            {
                "simulation": True,
                "simulation_image": "__FILE__",
                "isaac_camera_url": "tcp://127.0.0.1:5555",
            },
            "not both",
        ),
        (
            {"simulation": True, "isaac_camera_identity": "env_0.camera_1"},
            "isaac_camera_url is not",
        ),
        (
            {"simulation": True, "simulation_image": "/nonexistent/plate.jpg"},
            "does not exist",
        ),
        ({"simulation": True, "isaac_camera_timeout_s": 0}, "greater than 0"),
    ],
)
def test_inconsistent_settings_are_refused(
    settings: dict, message: str, png_image: Path
) -> None:
    """Each contradiction raises with a message that names the problem."""
    settings = {
        key: str(png_image) if value == "__FILE__" else value
        for key, value in settings.items()
    }
    with pytest.raises(ValidationError, match=message):
        CameraNodeConfig(**settings)


@pytest.mark.parametrize(
    "url",
    [
        "tcp://10.0.0.5:5555",
        "tcp://192.0.2.10:5555",
        "tcp://example.org:5555",
        "tcp://0.0.0.0:5555",
        "http://127.0.0.1:5555",
        "tcp://127.0.0.1",
        "127.0.0.1:5555",
    ],
)
def test_isaac_url_must_be_loopback(url: str) -> None:
    """The node refuses an Isaac address that is not tcp://<loopback>:<port>, even in simulation."""
    with pytest.raises(ValidationError, match="refused"):
        CameraNodeConfig(simulation=True, isaac_camera_url=url)
    with pytest.raises(ValueError, match="refused"):
        require_loopback(url)


@pytest.mark.parametrize(
    "url",
    [
        "tcp://127.0.0.1:5555",
        "tcp://127.0.0.2:6000",
        "tcp://[::1]:5555",
        "tcp://localhost:5555",
    ],
)
def test_loopback_urls_are_accepted(url: str) -> None:
    """127.0.0.0/8, ::1 and localhost are accepted."""
    assert require_loopback(url) == url
    assert (
        CameraNodeConfig(simulation=True, isaac_camera_url=url).isaac_camera_url == url
    )


@pytest.mark.parametrize(
    ("focus", "autofocus", "refused"),
    [
        (None, None, False),
        (0, None, False),
        (255, False, False),
        (300, None, True),
        (-1, False, True),
        (300, True, False),
    ],
)
def test_focus_rules_match_the_real_camera(
    focus: int, autofocus: bool, refused: bool
) -> None:
    """A focus outside 0 to 255 is an error unless autofocus is on, as on the real camera."""
    if refused:
        with pytest.raises(ValueError, match="between 0 and 255"):
            check_focus_arguments(focus, autofocus)
    else:
        check_focus_arguments(focus, autofocus)
