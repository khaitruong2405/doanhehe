#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "wifi_store.h"

esp_err_t gateway_wifi_start(void);
bool gateway_wifi_connected(void);
void gateway_wifi_get_info(char *ip, size_t ip_size, char *ssid, size_t ssid_size, int *rssi);
void gateway_wifi_set_ap_enabled(bool enabled);
bool gateway_wifi_ap_enabled(void);

/* Wi-Fi trial state, independent of vehicle control. */
typedef enum {
    GW_WIFI_IDLE = 0,
    GW_WIFI_PENDING,
    GW_WIFI_CONNECTING,
    GW_WIFI_WAIT_CONFIRM,
    GW_WIFI_FAILED
} gateway_wifi_trial_state_t;

esp_err_t gateway_wifi_trial_request(const wifi_credentials_t *config);
esp_err_t gateway_wifi_trial_confirm(void);
gateway_wifi_trial_state_t gateway_wifi_trial_state(void);

unsigned gateway_wifi_ap_client_count(void);
