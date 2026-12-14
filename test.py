"""
ble_control.py - control the ESP32 "AAC-Room" over BLE from the PC terminal.
Replies from the ESP32 (status, LDR readings, messages) are printed here too.

Install once:   pip install bleak
Run:            python ble_control.py

Keys: 1, 2, 3, 5, a, l, s, p, 0   (type a key + Enter)   |  'exit' to quit
"""
import asyncio
import sys
from bleak import BleakScanner, BleakClient

DEVICE_NAME = "AAC-Room"
RX_UUID = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"  # PC -> ESP32 (keys)
TX_UUID = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"  # ESP32 -> PC (replies)

HELP = ("Keys: 1=LED1  2=LED2  3=Fan  5=Night LED  a=LDR auto  "
        "l=LDR reading  s=status  p=relay mode  0=all off  | 'exit' to quit")


def on_notify(_sender, data: bytearray):
    # replies arrive in small chunks; print them as they come
    sys.stdout.write(data.decode("utf-8", errors="ignore"))
    sys.stdout.flush()


async def main():
    print(f"Scanning for '{DEVICE_NAME}' ...")
    device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=15.0)
    if device is None:
        print("Device not found. Check the ESP32 is powered, and that nothing "
              "else (phone/nRF Connect) is already connected to it.")
        return

    print(f"Found {device.name} [{device.address}], connecting ...")
    async with BleakClient(device) as client:
        await client.start_notify(TX_UUID, on_notify)
        print("Connected.")
        print(HELP)
        loop = asyncio.get_running_loop()
        while client.is_connected:
            text = await loop.run_in_executor(None, input, "> ")
            text = text.strip()
            if text.lower() in ("exit", "quit"):
                break
            if not text:
                continue
            try:
                await client.write_gatt_char(RX_UUID, text.encode("utf-8"), response=True)
                await asyncio.sleep(0.3)  # let the reply print before the next prompt
            except Exception as e:
                print("Send failed:", e)
                break
        try:
            await client.stop_notify(TX_UUID)
        except Exception:
            pass
    print("Disconnected.")


if __name__ == "__main__":
    asyncio.run(main())