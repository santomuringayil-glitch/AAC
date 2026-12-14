import time
from services.database import db_service

class ESP32Bridge:
    """
    Interfaces with physical ESP32 hardware via HTTP/REST or manages
    virtual smart home hardware simulation (Relay 1: Light, Relay 2: Fan, Relay 3: Buzzer, LDR, LED).
    """
    def __init__(self):
        self.last_heartbeat = time.time()

    def get_status(self):
        return db_service.get_devices()

    def set_device(self, device_name, state):
        """Sets relay or sensor output state."""
        return db_service.update_device(device_name, state)

    def process_ldr_reading(self, ldr_value, threshold=400):
        """
        Processes ambient light LDR sensor input.
        If LDR value < threshold (dark), low-light is detected, LED illuminator is turned ON.
        """
        is_dark = bool(ldr_value < threshold)
        devices = db_service.get_devices()
        if devices.get("ldr_dark") != is_dark:
            db_service.update_device("ldr_dark", is_dark)
            db_service.update_device("led", is_dark)
        return is_dark

esp32_bridge = ESP32Bridge()
