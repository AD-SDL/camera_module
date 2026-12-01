"""The camera node in simulation mode, driven through its REST routes in this process.

The node runs with no camera, no manager and no network: MADSci's clients fall back to local-only mode, and the
REST app is called through FastAPI's TestClient instead of a socket.
"""

import io
import time
import zipfile
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from madsci.client.resource_client import ResourceClient

from camera_rest_node import CameraNode, CameraNodeConfig
from camera_simulation import BUNDLED_TEST_IMAGE


@pytest.fixture(autouse=True)
def fresh_local_resource_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give each node an empty local template store.

    With no resource manager, MADSci 0.8.0 keeps templates in a class-level dict, and the second
    init_template for the same name in one process fails ("'Slot' object has no attribute 'version'").
    That is a MADSci local-only bug, not a camera one; it also breaks a reset without a manager.
    """
    monkeypatch.setattr(ResourceClient, "local_templates", {})


def make_node(**settings: Any) -> CameraNode:
    """A simulated node with registry resolution off, so nothing is written outside the test directory."""
    config = CameraNodeConfig(
        simulation=True,
        node_name="camera_1",
        enable_registry_resolution=False,
        enable_rate_limiting=False,
        **settings,
    )
    return CameraNode(node_config=config)


def wait_until_started(node: CameraNode, timeout_s: float = 30.0) -> None:
    """Wait for the startup thread to finish."""
    deadline = time.monotonic() + timeout_s
    while node.node_status.initializing and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not node.node_status.initializing, "node did not finish starting"


def run_action(client: TestClient, action: str, args: dict[str, Any]) -> dict[str, Any]:
    """Create, start and wait for an action the way RestNodeClient does; return the final result."""
    response = client.post(f"/action/{action}", json={"args": args})
    response.raise_for_status()
    action_id = response.json()["action_id"]
    client.post(f"/action/{action}/{action_id}/start").raise_for_status()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = client.get(f"/action/{action}/{action_id}/result").json()
        if result["status"] in (
            "succeeded",
            "failed",
            "cancelled",
            "not_ready",
            "unknown",
        ):
            return result
        time.sleep(0.05)
    raise AssertionError(f"{action} did not finish")


def download_single_file(client: TestClient, action: str, action_id: str) -> bytes:
    """Download an action's files as the ZIP RestNodeClient fetches, and return the one file in it."""
    response = client.get(f"/action/{action}/{action_id}/download")
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert len(names) == 1, names
        return archive.read(names[0])


@pytest.fixture
def static_node() -> CameraNode:
    """A started simulated node using the bundled test image."""
    node = make_node()
    node.start_node(testing=True)
    wait_until_started(node)
    yield node
    node.shutdown_handler()
    node.close()


def test_static_node_starts_ready_and_reports_simulation(
    static_node: CameraNode,
) -> None:
    """The node starts with no camera and says in its state that it is simulated."""
    assert static_node.node_status.ready, static_node.node_status.errors
    static_node.state_handler()
    assert static_node.node_state == {
        "camera_status": "connected",
        "simulation": "static_image",
    }


def test_take_picture_over_rest_returns_the_picture_file(
    static_node: CameraNode,
) -> None:
    """take_picture succeeds with no arguments and its file downloads as a JPEG of the test image."""
    client = TestClient(static_node.rest_api)
    result = run_action(client, "take_picture", {})
    assert result["status"] == "succeeded", result
    assert result["json_result"] is None
    content = download_single_file(client, "take_picture", result["action_id"])
    assert content.startswith(b"\xff\xd8\xff")
    picture = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
    assert picture.shape == cv2.imread(str(BUNDLED_TEST_IMAGE)).shape


def test_take_picture_with_focus_out_of_range_fails(static_node: CameraNode) -> None:
    """A focus the real camera refuses fails the action in simulation too."""
    client = TestClient(static_node.rest_api)
    result = run_action(client, "take_picture", {"focus": 300})
    assert result["status"] == "failed"
    assert "between 0 and 255" in str(result["errors"])


def test_actions_match_the_real_node(static_node: CameraNode) -> None:
    """Simulation adds no action and changes no argument: workflows run unchanged."""
    actions = static_node.node_info.actions
    assert set(actions) == {"take_picture", "read_barcode"}
    for name in ("take_picture", "read_barcode"):
        assert set(actions[name].args) == {"focus", "autofocus"}


def test_isaac_node_takes_the_picture_from_isaac(isaac_server: Any) -> None:
    """With the Isaac link, take_picture returns Isaac's JPEG, byte for byte."""
    node = make_node(isaac_camera_url=isaac_server.url)
    node.start_node(testing=True)
    wait_until_started(node)
    try:
        assert node.node_status.ready, node.node_status.errors
        node.state_handler()
        assert node.node_state == {"camera_status": "connected", "simulation": "isaac"}
        client = TestClient(node.rest_api)
        result = run_action(client, "take_picture", {})
        assert result["status"] == "succeeded", result
        content = download_single_file(client, "take_picture", result["action_id"])
        assert content == isaac_server.written[-1].read_bytes()
        assert {r["identity"] for r in isaac_server.requests} == {"env_0.camera_1"}
    finally:
        node.shutdown_handler()
        node.close()


def test_isaac_node_without_isaac_reports_why() -> None:
    """If the Isaac camera does not answer, startup fails with an error that names it."""
    pytest.importorskip("zmq")
    node = make_node(isaac_camera_url="tcp://127.0.0.1:9", isaac_camera_timeout_s=0.5)
    node.start_node(testing=True)
    wait_until_started(node)
    try:
        assert node.node_status.errored
        assert (
            "Isaac Sim camera env_0.camera_1 at tcp://127.0.0.1:9 does not answer"
            in str(node.node_status.errors)
        )
    finally:
        node.shutdown_handler()
        node.close()
