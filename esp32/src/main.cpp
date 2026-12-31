// ESP32-S3-Zero Stateless MCT-DDS Wi-Fi TCP Server (NDJSON + ArduinoJson v7)

#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESPmDNS.h>
#include <WiFi.h>

#include "mct_dds_core.h"
#include "secrets.h"

// Official Arduino-ESP32 macro: give loopTask 16 KB stack for ArduinoJson v7 + TCP
SET_LOOP_TASK_STACK_SIZE(16 * 1024);

namespace {

constexpr size_t RX_BUF_SIZE = 8192;
char g_rx_buf[RX_BUF_SIZE];
size_t g_rx_len = 0;
bool g_rx_overflow = false;

WiFiServer g_server(TCP_SERVER_PORT);
WiFiClient g_client;
dds::MCTDDSCore g_core;
dds::ElevatorSpecFixed g_init_specs[dds::MAX_ELEVATORS];
dds::ElevatorStateFixed g_alloc_states[dds::MAX_ELEVATORS];

bool parse_floor_set(JsonVariantConst raw, dds::FloorSetFixed& out) {
    if (raw.is<JsonObjectConst>()) {
        out.is_range = true;
        out.min_floor = raw["min"] | 0;
        out.max_floor = raw["max"] | 0;
        out.floor_count = 0;
        return true;
    }
    if (raw.is<JsonArrayConst>()) {
        out.is_range = false;
        out.floor_count = 0;
        for (JsonVariantConst item : raw.as<JsonArrayConst>()) {
            if (out.floor_count < dds::MAX_FLOORS) {
                out.floors[out.floor_count++] = item.as<int>();
            }
        }
        return out.floor_count > 0;
    }
    return false;
}

void handle_init(JsonDocument& doc, WiFiClient& client) {
    JsonArrayConst elevs = doc["building"]["elevators"].as<JsonArrayConst>();
    if (elevs.isNull()) {
        client.print("{\"status\":\"ERROR\",\"error\":\"Missing building.elevators\"}\n");
        return;
    }

    int count = 0;
    for (JsonObjectConst e : elevs) {
        if (count >= dds::MAX_ELEVATORS) break;
        auto& sp = g_init_specs[count];
        sp = dds::ElevatorSpecFixed{};
        const char* eid = e["id"] | "";
        std::strncpy(sp.id, eid, dds::MAX_ID_LEN - 1);
        sp.id[dds::MAX_ID_LEN - 1] = '\0';

        parse_floor_set(e["floors"], sp.floors);
        sp.max_persons = e["max_persons"] | 1;
        sp.max_weight_kg = e["max_weight_kg"] | 100.0;
        sp.door_open_s = e["door_open_s"] | 2.0;
        sp.door_close_s = e["door_close_s"] | 2.0;
        sp.max_speed_floors_per_s = e["max_speed_floors_per_s"] | 2.0;
        sp.acceleration_floors_per_s2 = e["acceleration_floors_per_s2"] | 1.0;
        sp.boarding_mean_s = e["boarding_time_s"]["mean"] | 1.0;
        ++count;
    }

    const double nominal_w = doc["nominal_weight_kg"] | 75.0;
    g_core.init(g_init_specs, count, nominal_w, true);
    client.print("{\"status\":\"OK\"}\n");
}

void handle_allocate(JsonDocument& doc, WiFiClient& client) {
    JsonObjectConst req_obj = doc["request"].as<JsonObjectConst>();
    JsonArrayConst st_arr = doc["elevator_states"].as<JsonArrayConst>();
    if (req_obj.isNull() || st_arr.isNull()) {
        client.print("{\"error\":\"Missing request or elevator_states\"}\n");
        return;
    }

    dds::RequestFixed req;
    const char* rid = req_obj["request_id"] | "";
    std::strncpy(req.request_id, rid, dds::MAX_ID_LEN - 1);
    req.request_id[dds::MAX_ID_LEN - 1] = '\0';
    req.time_s = req_obj["time_s"] | 0.0;
    req.src = req_obj["src"] | 0;
    req.dst = req_obj["dst"] | 0;

    int st_count = 0;
    for (JsonObjectConst s : st_arr) {
        if (st_count >= dds::MAX_ELEVATORS) break;
        auto& st = g_alloc_states[st_count];
        st = dds::ElevatorStateFixed{};
        const char* eid = s["elevator_id"] | "";
        std::strncpy(st.elevator_id, eid, dds::MAX_ID_LEN - 1);
        st.elevator_id[dds::MAX_ID_LEN - 1] = '\0';
        st.time_s = s["time_s"] | 0.0;
        st.floor = s["floor"] | 0;
        st.persons = s["persons"] | 0;
        st.load_kg = s["load_kg"] | 0.0;
        st.queue_len = 0;

        JsonArrayConst q = s["queue"].as<JsonArrayConst>();
        if (!q.isNull()) {
            for (JsonVariantConst fl : q) {
                if (st.queue_len < dds::MAX_QUEUE) {
                    st.queue[st.queue_len++] = fl.as<int>();
                }
            }
        }
        ++st_count;
    }

    dds::ResponseFixed resp = g_core.allocate(req, g_alloc_states, st_count);
    if (!resp.ok) {
        client.print("{\"error\":\"No eligible elevator\"}\n");
        return;
    }

    char out_buf[160];
    snprintf(
        out_buf,
        sizeof(out_buf),
        "{\"request_id\":\"%s\",\"elevator_id\":\"%s\"}\n",
        resp.request_id,
        resp.elevator_id
    );
    client.print(out_buf);
}

void process_line(const char* line, WiFiClient& client) {
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, line);
    if (err == DeserializationError::NoMemory) {
        client.print("{\"error\":\"JsonNoMemory\"}\n");
        return;
    }
    if (err) {
        client.print("{\"error\":\"JsonParseError\"}\n");
        return;
    }

    const char* msg_type = doc["type"] | "";
    if (std::strcmp(msg_type, "INIT") == 0) {
        handle_init(doc, client);
    } else if (std::strcmp(msg_type, "ALLOCATE") == 0) {
        handle_allocate(doc, client);
    } else {
        client.print("{\"error\":\"UnknownMessageType\"}\n");
    }
}

}  // namespace

void setup() {
    // Never block on while (!Serial) so the board boots headless without Serial Monitor
    Serial.begin(115200);
    delay(500);
    Serial.println("\n[ESP32-S3-Zero] Smart Elevator MCT-DDS Server booting...");

    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.print("Connecting to 2.4GHz Wi-Fi");
    while (WiFi.status() != WL_CONNECTED) {
        delay(250);
        Serial.print(".");
    }
    // Disable Wi-Fi Modem Sleep to avoid 50-200ms latency spikes
    WiFi.setSleep(false);

    Serial.println("\nWi-Fi connected!");
    Serial.print("IP address: ");
    Serial.println(WiFi.localIP());

    if (MDNS.begin(MDNS_HOSTNAME)) {
        MDNS.addService("elevator", "tcp", TCP_SERVER_PORT);
        Serial.printf("mDNS active: %s.local:%u\n", MDNS_HOSTNAME, TCP_SERVER_PORT);
    }

    g_server.begin();
    g_server.setNoDelay(true);
    Serial.printf("TCP NDJSON server listening on port %u\n", TCP_SERVER_PORT);
}

void loop() {
    // Always accept a new incoming client (prevents dead half-open TCP socket from locking server)
    WiFiClient incoming = g_server.accept();
    if (incoming) {
        if (g_client) {
            g_client.stop();
        }
        g_client = incoming;
        g_client.setNoDelay(true);  // Disable Nagle algorithm for sub-5ms RTT
        g_rx_len = 0;
        g_rx_overflow = false;
    }

    if (!g_client || !g_client.connected()) {
        return;
    }

    while (g_client.available() > 0) {
        int ch = g_client.read();
        if (ch < 0) break;
        if (ch == '\r') continue;

        if (ch == '\n') {
            if (g_rx_overflow) {
                g_client.print("{\"error\":\"RxBufferOverflow\"}\n");
            } else if (g_rx_len > 0) {
                g_rx_buf[g_rx_len] = '\0';
                process_line(g_rx_buf, g_client);
            }
            g_rx_len = 0;
            g_rx_overflow = false;
        } else if (g_rx_overflow) {
            // Silently discard remainder of oversized line until '\n' to preserve NDJSON framing
            continue;
        } else if (g_rx_len + 1 < RX_BUF_SIZE) {
            g_rx_buf[g_rx_len++] = static_cast<char>(ch);
        } else {
            g_rx_overflow = true;
        }
    }
}
