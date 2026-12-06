
#pragma once

#include "esp_err.h"

#define WIFI_SSID_SIZE      33
#define WIFI_PASSWORD_SIZE  64

typedef struct {
    char ssid[WIFI_SSID_SIZE];
    char password[WIFI_PASSWORD_SIZE];
} wifi_credentials_t;

// Initialize NVS
esp_err_t wifi_store_init(void);

// Load Wi-Fi credentials
esp_err_t wifi_store_load(wifi_credentials_t *config);

// Save Wi-Fi credentials
esp_err_t wifi_store_save(
    const wifi_credentials_t *config
);
