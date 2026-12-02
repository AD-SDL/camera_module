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
from camera_simulation import StaticImageCamera


class CameraNodeConfig(RestNodeConfig):
    """Configuration for the camera node module."""

    camera_address: Union[int, str] = Field(
        default=0,
        description="The camera device to use. An integer index (e.g. 0) selects by device order on Windows/Mac; a device path string (e.g. '/dev/video0') is used on Linux.",
    )

    simulation: bool = Field(
        default=False,
        description="Run with no camera device. take_picture returns the simulation_image file, otherwise a bundled test image. camera_address is ignored.",
    )
    simulation_image: Optional[Path] = Field(
        default=None,
        description="Simulation only. Image file that take_picture returns, read again for each picture. Default: the bundled test image.",
    )

    @field_validator("camera_address", mode="after")
    @classmethod
    def ensure_int_camera_address(cls, v: Any) -> Union[int, str]:
        """Validates that, if the camera address is a string that can be converted to an integer, it does so."""
        try:
            return int(v)
        except (ValueError, TypeError):
            return v

    @model_validator(mode="after")
    def simulation_settings_are_consistent(self) -> "CameraNodeConfig":
        """Refuse simulation settings that contradict each other, so a mistake stops the node at startup."""
        if self.simulation_image is None:
            return self
        if not self.simulation:
            raise ValueError(
                "simulation_image only works in simulation mode. Set simulation: true (NODE_SIMULATION=true) or remove it."
            )
        if not self.simulation_image.expanduser().is_file():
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

        Raises if the simulation image cannot be read. As with a real camera that is unplugged at startup, the
        node then reports the error, and a reset starts it again.
        """
        self.camera_interface = StaticImageCamera(self.config.simulation_image)
        description = self.camera_interface.describe()
        self.logger.log_info(f"Simulation mode: pictures come from the {description}")
        if self.camera_interface.test_connection():
            self.logger.log("Camera node initialized in simulation mode!")
        else:
            message = f"Simulation mode: the {description} cannot be read."
            self.logger.log_error(message)
            raise Exception(message)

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
