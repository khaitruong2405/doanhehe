
#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "esp_err.h"
#include "wifi_store.h"

typedef enum {
    WIFI_TRIAL_IDLE = 0,
    WIFI_TRIAL_PENDING,
    WIFI_TRIAL_CONNECTING,
    WIFI_TRIAL_WAIT_CONFIRM
} wifi_trial_state_t;


/* Wi-Fi station */

void adas_wifi_start(void);

void adas_wifi_poll(void);

bool adas_wifi_connected(void);

void adas_wifi_get_ip(char *buffer, size_t size);


/* Runtime Wi-Fi switching */

esp_err_t adas_wifi_trial_request(
    const wifi_credentials_t *config
);

esp_err_t adas_wifi_trial_confirm(void);

wifi_trial_state_t adas_wifi_trial_state(void);
