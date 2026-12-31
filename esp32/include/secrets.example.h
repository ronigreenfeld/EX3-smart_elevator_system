#pragma once

// Copy this file to esp32/include/secrets.h and fill in your 2.4 GHz Wi-Fi credentials.
// Note: esp32/include/secrets.h is listed in .gitignore and will NEVER be committed.
// ESP32-S3 supports 2.4 GHz Wi-Fi networks only (not 5 GHz).

static constexpr const char* WIFI_SSID = "YOUR_2_4GHZ_WIFI_SSID";
static constexpr const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
static constexpr uint16_t TCP_SERVER_PORT = 5000;
static constexpr const char* MDNS_HOSTNAME = "elevator-esp32";
