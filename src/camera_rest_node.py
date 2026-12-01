"""
REST-based node that interfaces with MADSci and provides a USB camera interface
"""

import traceback
from pathlib import Path
from typing import Annotated, Any, Optional, Union

from madsci.common.ownership import get_current_ownership_info
from madsci.common.types.node_types import RestNodeConfig
from madsci.common.types.resource_types import Slot
from madsci.node_module.helpers import action
from madsci.node_module.rest_node_module import RestNode
from pydantic import Field, field_validator, model_validator

from camera_interface import CameraInterface
from camera_simulation import IsaacCamera, StaticImageCamera, require_loopback


class CameraNodeConfig(RestNodeConfig):
    """Configuration for the camera node module."""

    camera_address: Union[int, str] = Field(
        default=0,
        description="The camera device to use. An integer index (e.g. 0) selects by device order on Windows/Mac; a device path string (e.g. '/dev/video0') is used on Linux.",
    )

    simulation: bool = Field(
        default=False,
        description="Run with no camera device. take_picture returns the Isaac Sim render when isaac_camera_url is set, otherwise the simulation_image file, otherwise a bundled test image. camera_address is ignored.",
    )
    simulation_image: Optional[Path] = Field(
        default=None,
        description="Simulation only. Image file that take_picture returns, read again for each picture. Default: the bundled test image. Cannot be combined with isaac_camera_url.",
    )
    isaac_camera_url: Optional[str] = Field(
        default=None,
        description="Simulation only, off by default. ZMQ address of the Isaac Sim camera handler (PRISM) on this machine, for example tcp://127.0.0.1:5555. Only loopback addresses are accepted, and the node must run on the same host as Isaac Sim. Needs pyzmq (the [isaac] extra).",
    )
    isaac_camera_identity: Optional[str] = Field(
        default=None,
        description="ZMQ identity of this camera in the Isaac scene. Default: env_0.<node_name>.",
    )
    isaac_camera_timeout_s: float = Field(
        default=30.0,
        gt=0,
        description="Longest wait for an Isaac Sim picture, in seconds.",
    )

    @field_validator("camera_address", mode="after")
    @classmethod
    def ensure_int_camera_address(cls, v: Any) -> Union[int, str]:
        """Validates that, if the camera address is a string that can be converted to an integer, it does so."""
        try:
            return int(v)
        except (ValueError, TypeError):
            return v

    @field_validator("isaac_camera_url", "isaac_camera_identity", mode="before")
    @classmethod
    def empty_string_is_unset(cls, v: Any) -> Any:
        """Treat an empty value (for example an empty environment variable) as not set."""
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("isaac_camera_url", mode="after")
    @classmethod
    def isaac_camera_url_is_loopback(cls, v: Optional[str]) -> Optional[str]:
        """Refuse an Isaac camera address that is not on this machine."""
        if v is not None:
            require_loopback(v)
        return v

    @model_validator(mode="after")
    def simulation_settings_are_consistent(self) -> "CameraNodeConfig":
        """Refuse simulation settings that contradict each other, so a mistake stops the node at startup."""
        if not self.simulation:
            stray = [
                name
                for name in (
                    "simulation_image",
                    "isaac_camera_url",
                    "isaac_camera_identity",
                )
                if getattr(self, name) is not None
            ]
            if stray:
                raise ValueError(
                    f"{', '.join(stray)} only work in simulation mode. Set simulation: true (NODE_SIMULATION=true) or remove them."
                )
            return self
        if self.simulation_image is not None and self.isaac_camera_url is not None:
            raise ValueError(
                "Set either simulation_image or isaac_camera_url, not both. With isaac_camera_url, pictures come from Isaac Sim, and falling back to a static image would hide a broken link."
            )
        if self.isaac_camera_identity is not None and self.isaac_camera_url is None:
            raise ValueError(
                "isaac_camera_identity is set but isaac_camera_url is not. Set isaac_camera_url too, or remove isaac_camera_identity."
            )
        if (
            self.simulation_image is not None
            and not self.simulation_image.expanduser().is_file()
        ):
            raise ValueError(
                f"simulation_image {self.simulation_image} does not exist or is not a file."
            )
        return self


class CameraNode(RestNode):
    """Node that interfaces with MADSci and provides a USB camera interface"""

    config: CameraNodeConfig = CameraNodeConfig()
    config_model = CameraNodeConfig
    camera_interface: Optional[CameraInterface] = None
    state_error_latch: bool = False

    def startup_handler(self) -> None:
        """Called to (re)initialize the node. Should be used to open connections to devices or initialize any other resources."""

        # Create picture capture deck template
        capture_deck_slot = Slot(
            resource_name="camera_capture_deck",
            resource_class="CameraCaptureDeck",
            capacity=1,
            attributes={
                "slot_type": "capture_deck",
                "can_capture": True,
                "light": "on",
                "description": "Camera capture deck where items are placed for imaging",
            },
        )

        self.resource_client.init_template(
            resource=capture_deck_slot,
            template_name="camera_capture_deck_slot",
            description="Template for camera capture deck slot. Represents the position where items are placed for picture taking.",
            required_overrides=["resource_name"],
            tags=["camera", "capture", "deck", "slot", "imaging"],
            created_by=self.node_info.node_id,
            version="1.0.0",
        )

        # Initialize capture deck resource
        deck_resource_name = "camera_capture_deck_" + str(self.node_info.node_name)
        self.capture_deck = self.resource_client.create_resource_from_template(
            template_name="camera_capture_deck_slot",
            resource_name=deck_resource_name,
            add_to_database=True,
            overrides={"owner": get_current_ownership_info().model_dump(mode="json")},
        )
        self.logger.log(
            f"Initialized capture deck resource from template: {self.capture_deck.resource_id}"
        )

        if self.config.simulation:
            self._start_simulated_camera()
            return

        # Initialize camera interface
        self.camera_interface = CameraInterface(self.config.camera_address)
        # Test camera connection
        if self.camera_interface.test_connection():
            self.logger.log("Camera node initialized!")
        else:
            self.logger.log_error("Failed to connect to camera during initialization")
            raise Exception("Unable to connect to camera")

    def _start_simulated_camera(self) -> None:
        """Set up the simulated camera. No camera device is opened.

        Raises if the simulation image cannot be read, pyzmq is missing for the Isaac link, or the Isaac camera
        handler does not answer. As with a real camera that is unplugged at startup, the node then reports the
        error, and a reset starts it again.
        """
        self.shutdown_handler()  # close an old Isaac link before opening a new one
        self.camera_interface = None
        if self.config.isaac_camera_url is not None:
            self.camera_interface = IsaacCamera(
                url=self.config.isaac_camera_url,
                identity=self.config.isaac_camera_identity
                or f"env_0.{self.node_info.node_name}",
                timeout_s=self.config.isaac_camera_timeout_s,
            )
        else:
            self.camera_interface = StaticImageCamera(self.config.simulation_image)
        description = self.camera_interface.describe()
        self.logger.log_info(f"Simulation mode: pictures come from the {description}")
        if self.camera_interface.test_connection():
            self.logger.log("Camera node initialized in simulation mode!")
        else:
            message = f"Simulation mode: the {description} does not answer."
            if isinstance(self.camera_interface, IsaacCamera):
                message += " Is Isaac Sim running with this camera?"
            self.logger.log_error(message)
            raise Exception(message)

    def shutdown_handler(self) -> None:
        """Close the Isaac Sim link, if there is one.

        PRISM's ROUTER refuses a second connection with an identity it still holds, so the old link must be
        closed before a reset opens a new one. A real camera is opened for each picture and needs nothing here.
        """
        if isinstance(self.camera_interface, IsaacCamera):
            self.camera_interface.close()

    def state_handler(self) -> None:
        """Periodically called to update the current state of the node."""
        camera_status = "disconnected"
        try:
            if self.camera_interface is not None:
                # Test if camera can be connected
                if self.camera_interface.test_connection():
                    camera_status = "connected"
                else:
                    camera_status = "disconnected"
                    if not self.state_error_latch:
                        self.logger.log_error("Camera connection test failed")
                        self.node_status.errors.append("Camera connection test failed")
                        self.node_status.errored = True
                    self.state_error_latch = True
        except Exception:
            camera_status = "disconnected"
            if not self.state_error_latch:
                self.logger.log_error(traceback.format_exc())
                self.node_status.errors.append(traceback.format_exc())
                self.node_status.errored = True
            self.state_error_latch = True
        finally:
            if camera_status == "connected":
                self.state_error_latch = False
                self.node_status.errored = False
            self.node_state = {"camera_status": camera_status}
            if self.config.simulation:
                self.node_state["simulation"] = getattr(
                    self.camera_interface, "source", "not started"
                )

    @action
    def take_picture(
        self, focus: Optional[int] = None, autofocus: Optional[bool] = None
    ) -> Annotated[Path, "The picture taken by the camera"]:
        """Action that takes a picture using the configured camera. The focus used can be set using the focus parameter."""

        if self.camera_interface is None:
            raise Exception("Camera interface is not initialized")

        try:
            image_path = self.camera_interface.take_picture(
                focus=focus, autofocus=autofocus
            )
            self.logger.log_info(f"Picture taken and saved to {image_path}")
            return image_path
        except Exception as e:
            self.logger.log_error(f"Failed to take picture: {e}")
            raise

    @action
    def read_barcode(
        self,
        focus: Optional[int] = None,
        autofocus: Optional[bool] = None,
    ) -> tuple[
        Annotated[
            str,
            "The barcode read from the image, or an empty string if no barcode was found",
        ],
        Annotated[Path, "The picture taken by the camera"],
    ]:
        """
        Takes an image and returns the values of any barcodes present in the image. Camera focus can be adjusted using the provided parameters if necessary.

        Args:
            focus (Optional[int]): The desired focus value (used if autofocus is disabled).
            autofocus (Optional[bool]): Whether to enable or disable autofocus.

        Returns:
            A tuple containing:
                - The barcode string (empty if no barcode found)
                - Path to the captured image

        """
        if self.camera_interface is None:
            raise Exception("Camera interface is not initialized")

        try:
            barcode, image_path = self.camera_interface.read_barcode(
                focus=focus, autofocus=autofocus
            )
            if barcode:
                self.logger.log_info(f"Barcode read: {barcode}")
            else:
                self.logger.log_info("No barcode detected in image")
            return barcode, image_path
        except Exception as e:
            self.logger.log_error(f"Failed to read barcode: {e}")
            raise


if __name__ == "__main__":
    camera_node = CameraNode()
    camera_node.start_node()
