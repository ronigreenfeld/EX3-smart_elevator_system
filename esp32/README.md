# ESP32-S3-Zero Stateless MCT-DDS Firmware

Runs the identical stateless `MCT-DDS` allocation core (`include/mct_dds_core.h`) on an **ESP32-S3-Zero** microcontroller over Wi-Fi TCP (NDJSON).

## Setup & Flashing (PlatformIO / Arduino IDE)

1. Copy `esp32/include/secrets.example.h` to `esp32/include/secrets.h` (git-ignored) and set your **2.4 GHz** Wi-Fi SSID & password.
2. Flash the firmware to your ESP32-S3-Zero (e.g., via PlatformIO in VS Code using `esp32/platformio.ini` — already configured with `ARDUINO_USB_MODE=1`, `ARDUINO_USB_CDC_ON_BOOT=1`, `4MB` QSPI flash, and `ArduinoJson@^7.0.0`).
3. Open Serial Monitor at `115200` baud to verify Wi-Fi connection, IP address, and mDNS (`elevator-esp32.local:5000`).

## Running PC Simulator Against Live ESP32

```bash
# CLI run against live ESP32 (mDNS or numeric IP)
python -m src.cli simulate \
  --config configs/office_20f_4e.json \
  --requests configs/example_small.csv \
  --output outputs/esp32_output.csv \
  --algorithm esp32 \
  --esp-host elevator-esp32.local \
  --esp-port 5000 \
  --esp-timeout-ms 500 \
  --esp-mode STRICT

# Live Hardware-in-the-Loop (HIL) parity test against Python MCT-DDS
$env:ESP32_HOST="elevator-esp32.local"
python -m pytest tests/test_esp32_hil.py -v
```
