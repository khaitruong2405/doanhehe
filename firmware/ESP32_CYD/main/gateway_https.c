#include "gateway_https.h"
#include "gateway_wifi.h"
#include "wifi_security_config.h"
#include "esp_https_server.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_system.h"
#include "cJSON.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>

#define BODY_MAX 1024
static const char *TAG = "GW_HTTPS";
static httpd_handle_t server;

static void secure_clear(void *data, size_t size) {
    volatile unsigned char *p = data;
    while (size--) *p++ = 0;
}

static esp_err_t reply(httpd_req_t *req, const char *status, const char *body) {
    httpd_resp_set_status(req, status);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, body);
}

static bool authorized(httpd_req_t *req) {
    static const char expected[] = "Bearer " WIFI_API_TOKEN;
    char received[sizeof(expected)] = {0};
    bool ok = false;
    if (httpd_req_get_hdr_value_len(req, "Authorization") == sizeof(expected) - 1 &&
        httpd_req_get_hdr_value_str(req, "Authorization", received, sizeof(received)) == ESP_OK) {
        unsigned char difference = 0;
        for (size_t i = 0; i < sizeof(expected) - 1; ++i)
            difference |= (unsigned char)received[i] ^ (unsigned char)expected[i];
        ok = difference == 0;
    }
    secure_clear(received, sizeof(received));
    if (!ok) {
        httpd_resp_set_hdr(req, "WWW-Authenticate", "Bearer");
        reply(req, "401 Unauthorized", "{\"ok\":false,\"error\":\"UNAUTHORIZED\"}");
    }
    return ok;
}

static const char *trial_name(gateway_wifi_trial_state_t state) {
    switch (state) {
        case GW_WIFI_IDLE: return "IDLE";
        case GW_WIFI_PENDING: return "PENDING";
        case GW_WIFI_CONNECTING: return "CONNECTING";
        case GW_WIFI_WAIT_CONFIRM: return "WAIT_CONFIRM";
        case GW_WIFI_FAILED: return "FAILED";
        default: return "UNKNOWN";
    }
}

static esp_err_t status_handler(httpd_req_t *req) {
    if (!authorized(req)) return ESP_FAIL;
    char ip[16], ssid[33], mac[18];
    int rssi = 0;
    uint8_t raw_mac[6] = {0};
    if (esp_wifi_get_mac(WIFI_IF_STA, raw_mac) != ESP_OK)
        return reply(req, "500 Internal Server Error", "{\"ok\":false,\"error\":\"MAC_UNAVAILABLE\"}");
    snprintf(mac, sizeof(mac), "%02x:%02x:%02x:%02x:%02x:%02x",
             raw_mac[0], raw_mac[1], raw_mac[2], raw_mac[3], raw_mac[4], raw_mac[5]);
    gateway_wifi_get_info(ip, sizeof(ip), ssid, sizeof(ssid), &rssi);
    wifi_ap_record_t ap = {0};
    bool connected = gateway_wifi_connected();
    bool ap_enabled = gateway_wifi_ap_enabled();
    int channel = connected && esp_wifi_sta_get_ap_info(&ap) == ESP_OK ? ap.primary : 0;
    cJSON *root = cJSON_CreateObject();
    if (!root) return reply(req, "500 Internal Server Error", "{\"ok\":false,\"error\":\"OOM\"}");
    bool valid = cJSON_AddBoolToObject(root, "ok", true) &&
        cJSON_AddStringToObject(root, "device", "esp32-cyd") &&
        cJSON_AddStringToObject(root, "device_id", mac) &&
        cJSON_AddStringToObject(root, "mac", mac) &&
        cJSON_AddStringToObject(root, "tls_name", "adas-cyd") &&
        cJSON_AddStringToObject(root, "mode", ap_enabled ? "APSTA" : "STA") &&
        cJSON_AddBoolToObject(root, "wifi_connected", connected) &&
        cJSON_AddStringToObject(root, "ip", ip) &&
        cJSON_AddStringToObject(root, "ssid", ssid) &&
        cJSON_AddNumberToObject(root, "rssi", rssi) &&
        cJSON_AddNumberToObject(root, "channel", channel) &&
        cJSON_AddBoolToObject(root, "ap_enabled", ap_enabled) &&
        cJSON_AddNumberToObject(root, "http_port", 80) &&
        cJSON_AddNumberToObject(root, "https_port", 443) &&
        cJSON_AddBoolToObject(root, "wifi_config_supported", true) &&
        cJSON_AddStringToObject(root, "trial_state", trial_name(gateway_wifi_trial_state())) &&
        cJSON_AddNumberToObject(root, "free_heap_bytes", esp_get_free_heap_size());
    char *json = valid ? cJSON_PrintUnformatted(root) : NULL;
    cJSON_Delete(root);
    if (!json) return reply(req, "500 Internal Server Error", "{\"ok\":false,\"error\":\"OOM\"}");
    esp_err_t err = reply(req, "200 OK", json);
    cJSON_free(json);
    return err;
}

static esp_err_t config_handler(httpd_req_t *req) {
    if (!authorized(req)) return ESP_FAIL;
    if (!req->content_len || req->content_len > BODY_MAX) {
        reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"INVALID_BODY_SIZE\"}");
        return ESP_FAIL;
    }
    char body[BODY_MAX + 1] = {0};
    size_t received = 0;
    while (received < req->content_len) {
        int n = httpd_req_recv(req, body + received, req->content_len - received);
        if (n <= 0) {
            secure_clear(body, sizeof(body));
            return ESP_FAIL;
        }
        received += (size_t)n;
    }
    body[received] = '\0';
    /* Reject embedded NUL, including JSON-escaped NUL. */
    if (memchr(body, 0, received) || strstr(body, "\\u0000")) {
        secure_clear(body, sizeof(body));
        return reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"INVALID_JSON\"}");
    }
    cJSON *root = cJSON_ParseWithLengthOpts(body, received + 1, NULL, true);
    secure_clear(body, sizeof(body));
    if (!cJSON_IsObject(root)) {
        cJSON_Delete(root);
        return reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"INVALID_JSON\"}");
    }
    cJSON *ssid = cJSON_GetObjectItemCaseSensitive(root, "ssid");
    cJSON *pass = cJSON_GetObjectItemCaseSensitive(root, "password");
    wifi_credentials_t credentials = {0};
    bool valid = cJSON_IsString(ssid) && cJSON_IsString(pass) && ssid->valuestring && pass->valuestring;
    if (valid) {
        size_t sl = strlen(ssid->valuestring), pl = strlen(pass->valuestring);
        valid = sl >= 1 && sl < sizeof(credentials.ssid) && pl >= 8 && pl < sizeof(credentials.password);
        for (size_t i = 0; valid && i < pl; ++i) {
            unsigned char ch = (unsigned char)pass->valuestring[i];
            if (ch < 32 || ch > 126) valid = false;
        }
        if (valid) {
            memcpy(credentials.ssid, ssid->valuestring, sl);
            memcpy(credentials.password, pass->valuestring, pl);
        }
    }
    if (cJSON_IsString(pass) && pass->valuestring) secure_clear(pass->valuestring, strlen(pass->valuestring));
    cJSON_Delete(root);
    if (!valid) {
        secure_clear(&credentials, sizeof(credentials));
        return reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"INVALID_CREDENTIALS\"}");
    }
    esp_err_t err = gateway_wifi_trial_request(&credentials);
    secure_clear(&credentials, sizeof(credentials));
    if (err == ESP_ERR_INVALID_ARG) return reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"INVALID_CREDENTIALS\"}");
    if (err == ESP_ERR_INVALID_STATE) return reply(req, "409 Conflict", "{\"ok\":false,\"error\":\"TRIAL_UNAVAILABLE\"}");
    if (err != ESP_OK) return reply(req, "500 Internal Server Error", "{\"ok\":false,\"error\":\"TRIAL_FAILED\"}");
    return reply(req, "202 Accepted", "{\"ok\":true,\"trial_state\":\"PENDING\",\"apply_delay_ms\":2000,\"connect_timeout_ms\":30000,\"confirm_timeout_ms\":90000}");
}

static esp_err_t confirm_handler(httpd_req_t *req) {
    if (!authorized(req)) return ESP_FAIL;
    if (req->content_len != 0) {
        reply(req, "400 Bad Request", "{\"ok\":false,\"error\":\"EXPECTED_EMPTY_BODY\"}");
        return ESP_FAIL;
    }
    esp_err_t err = gateway_wifi_trial_confirm();
    if (err == ESP_ERR_INVALID_STATE) return reply(req, "409 Conflict", "{\"ok\":false,\"error\":\"NOT_READY_TO_CONFIRM\"}");
    if (err != ESP_OK) return reply(req, "500 Internal Server Error", "{\"ok\":false,\"error\":\"SAVE_FAILED\"}");
    return reply(req, "200 OK", "{\"ok\":true,\"saved\":true,\"trial_state\":\"IDLE\"}");
}

esp_err_t gateway_https_start(void) {
    if (server) return ESP_OK;
    httpd_ssl_config_t cfg = HTTPD_SSL_CONFIG_DEFAULT();
    cfg.servercert = WIFI_TLS_CERT;
    cfg.servercert_len = sizeof(WIFI_TLS_CERT);
    cfg.prvtkey_pem = WIFI_TLS_KEY;
    cfg.prvtkey_len = sizeof(WIFI_TLS_KEY);
    cfg.transport_mode = HTTPD_SSL_TRANSPORT_SECURE;
    cfg.port_secure = 443;
    cfg.httpd.ctrl_port = 32770;
    cfg.httpd.stack_size = 12288;
    cfg.httpd.max_open_sockets = 1;
    cfg.httpd.max_uri_handlers = 4;
    cfg.httpd.lru_purge_enable = true;
    cfg.httpd.recv_wait_timeout = 3;
    cfg.httpd.send_wait_timeout = 3;
    esp_err_t err = httpd_ssl_start(&server, &cfg);
    if (err != ESP_OK) { server = NULL; return err; }
    const httpd_uri_t routes[] = {
        {.uri = "/api/wifi/status", .method = HTTP_GET, .handler = status_handler},
        {.uri = "/api/wifi/config", .method = HTTP_POST, .handler = config_handler},
        {.uri = "/api/wifi/confirm", .method = HTTP_POST, .handler = confirm_handler},
    };
    for (size_t i = 0; i < sizeof(routes)/sizeof(routes[0]); ++i) {
        err = httpd_register_uri_handler(server, &routes[i]);
        if (err != ESP_OK) {
            httpd_ssl_stop(server);
            server = NULL;
            return err;
        }
    }
    ESP_LOGI(TAG, "Wi-Fi HTTPS ready on port 443; free heap: %lu", (unsigned long)esp_get_free_heap_size());
    return ESP_OK;
}
