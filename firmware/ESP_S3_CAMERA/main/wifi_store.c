
#include "wifi_store.h"

#include <stdbool.h>
#include <string.h>

#include "nvs.h"
#include "nvs_flash.h"
#include "esp_log.h"

#define WIFI_NAMESPACE "adas_wifi"
#define WIFI_KEY       "credentials"

static const char *TAG = "wifi_store";

static bool valid_config(
    const wifi_credentials_t *config
)
{
    if (config == NULL) {
        return false;
    }

    size_t ssid_len = strnlen(
        config->ssid,
        WIFI_SSID_SIZE
    );

    size_t password_len = strnlen(
        config->password,
        WIFI_PASSWORD_SIZE
    );

    if (ssid_len < 1 || ssid_len > 32) {
        return false;
    }

    if (password_len < 8 || password_len > 63) {
        return false;
    }

    for (size_t i = 0; i < password_len; i++) {

        unsigned char c = config->password[i];

        if (c < 32 || c > 126) {
            return false;
        }
    }

    return true;
}

esp_err_t wifi_store_init(void)
{
    esp_err_t err = nvs_flash_init();

    if (err != ESP_OK) {

        ESP_LOGE(
            TAG,
            "NVS init failed: %s",
            esp_err_to_name(err)
        );

        return err;
    }

    ESP_LOGI(TAG, "NVS initialized");

    return ESP_OK;
}

esp_err_t wifi_store_load(
    wifi_credentials_t *config
)
{
    if (config == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    nvs_handle_t handle;

    esp_err_t err = nvs_open(
        WIFI_NAMESPACE,
        NVS_READONLY,
        &handle
    );

    if (err != ESP_OK) {
        return err;
    }

    wifi_credentials_t stored = {0};

    size_t size = sizeof(stored);

    err = nvs_get_blob(
        handle,
        WIFI_KEY,
        &stored,
        &size
    );

    nvs_close(handle);

    if (err != ESP_OK) {
        return err;
    }

    if (size != sizeof(stored)) {
        return ESP_ERR_INVALID_SIZE;
    }

    if (!valid_config(&stored)) {
        return ESP_ERR_INVALID_ARG;
    }

    *config = stored;

    ESP_LOGI(TAG, "Wi-Fi credentials loaded");

    return ESP_OK;
}

esp_err_t wifi_store_save(
    const wifi_credentials_t *config
)
{
    if (!valid_config(config)) {
        return ESP_ERR_INVALID_ARG;
    }

    nvs_handle_t handle;

    esp_err_t err = nvs_open(
        WIFI_NAMESPACE,
        NVS_READWRITE,
        &handle
    );

    if (err != ESP_OK) {
        return err;
    }

    err = nvs_set_blob(
        handle,
        WIFI_KEY,
        config,
        sizeof(*config)
    );

    if (err == ESP_OK) {
        err = nvs_commit(handle);
    }

    nvs_close(handle);

    if (err != ESP_OK) {

        ESP_LOGE(
            TAG,
            "Save failed: %s",
            esp_err_to_name(err)
        );

        return err;
    }

    ESP_LOGI(TAG, "Wi-Fi credentials saved");

    return ESP_OK;
}
