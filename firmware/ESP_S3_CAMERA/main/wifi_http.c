
#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_mac.h"
#include "esp_http_server.h"

#include "cJSON.h"

#include "wifi_http.h"
#include "wifi_https.h"
#include "wifi_station.h"

static const char *TAG = "wifi_http";


/* Convert state to string */

static const char *trial_state_name(void)
{
    switch (adas_wifi_trial_state()) {

        case WIFI_TRIAL_PENDING:
            return "PENDING";

        case WIFI_TRIAL_CONNECTING:
            return "CONNECTING";

        case WIFI_TRIAL_WAIT_CONFIRM:
            return "WAIT_CONFIRM";

        case WIFI_TRIAL_IDLE:
        default:
            return "IDLE";
    }
}


/* GET /api/wifi/status */

esp_err_t wifi_http_status_handler(
    httpd_req_t *request
)
{
    bool connected = adas_wifi_connected();

    char ip[16] = {0};
    char ssid[33] = {0};
    char mac_text[18] = {0};

    uint8_t mac[6] = {0};

    wifi_ap_record_t ap = {0};

    int rssi = 0;
    int channel = 0;

    adas_wifi_get_ip(ip, sizeof(ip));

    if (connected &&
        esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {

        memcpy(ssid, ap.ssid, 32);

        rssi = ap.rssi;
        channel = ap.primary;
    }

    if (esp_read_mac(mac, ESP_MAC_WIFI_STA)
        == ESP_OK) {

        snprintf(
            mac_text,
            sizeof(mac_text),
            "%02X:%02X:%02X:%02X:%02X:%02X",
            mac[0], mac[1], mac[2],
            mac[3], mac[4], mac[5]
        );
    }

    cJSON *json = cJSON_CreateObject();

    if (!json) {

        return httpd_resp_send_err(
            request,
            HTTPD_500_INTERNAL_SERVER_ERROR,
            "JSON allocation failed"
        );
    }

    cJSON_AddStringToObject(
        json, "device", "esp32s3-cam"
    );

    cJSON_AddStringToObject(
        json, "hostname", "adas-camera"
    );

    cJSON_AddBoolToObject(
        json, "connected", connected
    );

    cJSON_AddStringToObject(
        json, "ssid", ssid
    );

    cJSON_AddStringToObject(
        json, "ip", ip
    );

    cJSON_AddStringToObject(
        json, "mac", mac_text
    );

    cJSON_AddStringToObject(
        json, "mode", "STA"
    );

    cJSON_AddNumberToObject(
        json, "rssi", rssi
    );

    cJSON_AddNumberToObject(
        json, "channel", channel
    );

    cJSON_AddNumberToObject(
        json, "http_port", 80
    );

    cJSON_AddNumberToObject(
        json, "stream_port", 81
    );

    cJSON_AddNumberToObject(
        json, "https_port", 443
    );

    cJSON_AddStringToObject(
        json,
        "trial_state",
        trial_state_name()
    );

    cJSON_AddBoolToObject(
        json,
        "wifi_config_supported",
        wifi_https_ready()
    );

    char *response =
        cJSON_PrintUnformatted(json);

    cJSON_Delete(json);

    if (!response) {

        return httpd_resp_send_err(
            request,
            HTTPD_500_INTERNAL_SERVER_ERROR,
            "JSON serialization failed"
        );
    }

    httpd_resp_set_type(
        request,
        "application/json"
    );

    httpd_resp_set_hdr(
        request,
        "Cache-Control",
        "no-store"
    );

    esp_err_t err = httpd_resp_sendstr(
        request,
        response
    );

    cJSON_free(response);

    return err;
}


/* Register HTTP Wi-Fi status API */

esp_err_t wifi_http_register(
    httpd_handle_t server
)
{
    if (!server) {

        return ESP_ERR_INVALID_ARG;
    }

    const httpd_uri_t route = {

        .uri = "/api/wifi/status",

        .method = HTTP_GET,

        .handler = wifi_http_status_handler,

        .user_ctx = NULL
    };

    esp_err_t err =
        httpd_register_uri_handler(
            server,
            &route
        );

    if (err == ESP_OK) {

        ESP_LOGI(
            TAG,
            "Wi-Fi status API registered"
        );
    }

    return err;
}
