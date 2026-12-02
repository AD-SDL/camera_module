"""Simulation settings: defaults and the consistency checks that stop the node at startup."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from camera_rest_node import CameraNodeConfig
from camera_simulation import check_focus_arguments


def test_simulation_is_off_by_default() -> None:
    """A config with no simulation settings is the real camera, unchanged."""
    config = CameraNodeConfig()
    assert config.simulation is False
    assert config.simulation_image is None


def test_simulation_alone_is_valid() -> None:
    """simulation: true with nothing else uses the bundled test image."""
    assert CameraNodeConfig(simulation=True).simulation is True


def test_settings_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, png_image: Path
) -> None:
    """NODE_SIMULATION and NODE_SIMULATION_IMAGE are read like the other node settings."""
    monkeypatch.setenv("NODE_SIMULATION", "true")
    monkeypatch.setenv("NODE_SIMULATION_IMAGE", str(png_image))
    config = CameraNodeConfig()
    assert config.simulation is True
    assert config.simulation_image == png_image


def test_camera_address_is_unchanged_by_simulation() -> None:
    """camera_address keeps its own rules (a numeric string becomes an index, anything else stays a string)."""
    assert CameraNodeConfig(camera_address="2").camera_address == 2
    assert (
        CameraNodeConfig(camera_address="/dev/video0").camera_address == "/dev/video0"
    )


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"simulation_image": "__FILE__"}, "only works in simulation mode"),
        (
            {"simulation": True, "simulation_image": "/nonexistent/plate.jpg"},
            "does not exist",
        ),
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
