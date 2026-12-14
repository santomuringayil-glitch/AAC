import time
import json
import urllib.request

SERVER_URL = "http://127.0.0.1:5000/api/esp32/status"

def run_simulator():
    print("=========================================================")
    print("🤖 VIRTUAL ESP32 HARDWARE SIMULATOR ACTIVE")
    print("Polling Flask Server at:", SERVER_URL)
    print("=========================================================")

    while True:
        try:
            # Simulate LDR ambient reading (normal = 800)
            req_data = json.dumps({"ldr_value": 800}).encode('utf-8')
            req = urllib.request.Request(SERVER_URL, data=req_data, headers={'Content-Type': 'application/json'})
            
            with urllib.request.urlopen(req) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                dev = data.get("devices", {})
                print(f"[{time.strftime('%H:%M:%S')}] ESP32 Poll Status -> Light: {dev.get('light')} | Fan: {dev.get('fan')} | Buzzer: {dev.get('buzzer')} | LED: {dev.get('led')}")
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] Waiting for Flask server connection...")

        time.sleep(2)

if __name__ == '__main__':
    run_simulator()
