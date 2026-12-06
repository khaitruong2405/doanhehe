#include "gateway_wifi.h"
#include "gateway_network_config.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_timer.h"
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

#define WIFI_OK BIT0
#define STA_STOPPED BIT1
#define RETRY_US 3000000LL
#define APPLY_DELAY_US 2000000LL
#define CONNECT_TIMEOUT_US 30000000LL
#define CONFIRM_TIMEOUT_US 90000000LL

static const char *TAG = "GW_WIFI";
static EventGroupHandle_t events;
static SemaphoreHandle_t wifi_lock;
static esp_netif_t *sta_netif;
static esp_netif_t *ap_netif;
static atomic_bool started = false;
static atomic_bool ap_active = false;
static atomic_uint ap_client_mask;
unsigned gateway_wifi_ap_client_count(void) {return (unsigned)__builtin_popcount(atomic_load(&ap_client_mask));}
static atomic_bool connect_due = false;
static int64_t last_attempt = -RETRY_US;
static wifi_credentials_t active_config;
static wifi_credentials_t trial_config;
static gateway_wifi_trial_state_t trial_state = GW_WIFI_IDLE;
static int64_t deadline;

static bool credentials_valid(const wifi_credentials_t *c) {
    if (!c) return false;
    size_t ssid = strnlen(c->ssid, sizeof(c->ssid));
    size_t pass = strnlen(c->password, sizeof(c->password));
    if (ssid < 1 || ssid > 32 || pass < 8 || pass > 63) return false;
    for (size_t i = 0; i < pass; ++i) {
        unsigned char b = (unsigned char)c->password[i];
        if (b < 32 || b > 126) return false;
    }
    return true;
}

static void station_config(wifi_config_t *out, const wifi_credentials_t *c) {
    memset(out, 0, sizeof(*out));
    memcpy(out->sta.ssid, c->ssid, strlen(c->ssid));
    memcpy(out->sta.password, c->password, strlen(c->password));
    out->sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    out->sta.pmf_cfg.capable = true;
    out->sta.pmf_cfg.required = false;
}

static wifi_config_t softap_config(void) {
    wifi_config_t cfg = {
        .ap = {
            .ssid = "esp32_control",
            .ssid_len = sizeof("esp32_control") - 1,
            .channel = 1,
            .password = "12345678", /* existing phone/HMI configuration */
            .max_connection = 4,
            .authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    return cfg;
}

static void wifi_events(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        xEventGroupClearBits(events, WIFI_OK | STA_STOPPED);
        atomic_store(&connect_due, true);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_STOP) {
        xEventGroupClearBits(events, WIFI_OK);
        atomic_store(&connect_due, false);
        xEventGroupSetBits(events, STA_STOPPED);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(events, WIFI_OK);
        atomic_store(&connect_due, true);
        ESP_LOGW(TAG, "STA disconnected");
    } else if (base == IP_EVENT && id == IP_EVENT_STA_LOST_IP) {
        xEventGroupClearBits(events, WIFI_OK);
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        if (event->esp_netif != sta_netif) return;
        atomic_store(&connect_due, false);
        xEventGroupSetBits(events, WIFI_OK);
        ESP_LOGI(TAG, "STA IP: " IPSTR, IP2STR(&event->ip_info.ip));
    } else if(base==WIFI_EVENT && id==WIFI_EVENT_AP_STACONNECTED) {
        const wifi_event_ap_staconnected_t *event=data;
        if(event->aid<32)atomic_fetch_or(&ap_client_mask,1U<<event->aid);
        ESP_LOGI(TAG,"Phone AP joined: clients=%u",gateway_wifi_ap_client_count());
    } else if(base==WIFI_EVENT && id==WIFI_EVENT_AP_STADISCONNECTED) {
        const wifi_event_ap_stadisconnected_t *event=data;
        if(event->aid<32)atomic_fetch_and(&ap_client_mask,~(1U<<event->aid));
        ESP_LOGW(TAG,"Phone AP left: reason=%u clients=%u",(unsigned)event->reason,gateway_wifi_ap_client_count());
    } else if(base==WIFI_EVENT && id==WIFI_EVENT_AP_STOP) {
        atomic_store(&ap_client_mask,0);
        ESP_LOGW(TAG,"SoftAP stopped");
    }
}

bool gateway_wifi_connected(void) {
    return events && ((xEventGroupGetBits(events) & WIFI_OK) != 0);
}

static bool network_ready(const wifi_credentials_t *c) {
    if (!gateway_wifi_connected()) return false;
    wifi_ap_record_t ap = {0};
    esp_netif_ip_info_t ip = {0};
    if (esp_wifi_sta_get_ap_info(&ap) != ESP_OK) return false;
    size_t actual = strnlen((const char *)ap.ssid, sizeof(ap.ssid));
    size_t expected = strlen(c->ssid);
    if (actual != expected || memcmp(ap.ssid, c->ssid, expected) != 0) return false;
    return esp_netif_get_ip_info(sta_netif, &ip) == ESP_OK && ip.ip.addr != 0;
}

/* Called only with wifi_lock held by the Wi-Fi worker.
 * Switch off STA while leaving AP enabled, then restore APSTA.
 * Do not call esp_wifi_stop(): that would also stop SoftAP.
 * If STA_STOP is not observed, fail closed rather than confirming stale IP.
 */
static esp_err_t apply_station(const wifi_credentials_t *c) {
    wifi_mode_t mode;
    esp_err_t err = esp_wifi_get_mode(&mode);
    if (err != ESP_OK) return err;
    atomic_store(&connect_due, false);
    xEventGroupClearBits(events, WIFI_OK | STA_STOPPED);
    if (mode == WIFI_MODE_APSTA) {
        err = esp_wifi_set_mode(WIFI_MODE_AP);
        if (err != ESP_OK) return err;
        EventBits_t bits = xEventGroupWaitBits(events, STA_STOPPED, pdTRUE,
                                               pdTRUE, pdMS_TO_TICKS(2000));
        if (!(bits & STA_STOPPED)) return ESP_ERR_TIMEOUT;
    } else if (mode != WIFI_MODE_AP) {
        return ESP_ERR_INVALID_STATE;
    }

    wifi_config_t cfg;
    station_config(&cfg, c);
    err = esp_wifi_set_mode(WIFI_MODE_APSTA);
    if (err != ESP_OK) return err;
    err = esp_wifi_set_config(WIFI_IF_STA, &cfg);
    if (err != ESP_OK) {
        /* Keep the recovery AP up; do not connect using ambiguous settings. */
        atomic_store(&connect_due, false);
        (void)esp_wifi_set_mode(WIFI_MODE_AP);
        return err;
    }
    last_attempt = -RETRY_US;
    atomic_store(&connect_due, true);
    return ESP_OK;
}

static void rollback(void) {
    ESP_LOGW(TAG, "Trial failed; restoring previous STA configuration");
    esp_err_t err = apply_station(&active_config);
    memset(&trial_config, 0, sizeof(trial_config));
    deadline = 0;
    /* FAILED reports a failed trial, even if old STA reconnects later. */
    trial_state = GW_WIFI_FAILED;
    if (err != ESP_OK) {
        atomic_store(&connect_due, false);
        xEventGroupClearBits(events, WIFI_OK);
        (void)esp_wifi_set_mode(WIFI_MODE_AP);
        ESP_LOGE(TAG, "Rollback apply failed: %s", esp_err_to_name(err));
    }
}

static void wifi_worker(void *arg) {
    (void)arg;
    for (;;) {
        xSemaphoreTake(wifi_lock, portMAX_DELAY);
        int64_t now = esp_timer_get_time();
        switch (trial_state) {
            case GW_WIFI_PENDING:
                if (now >= deadline) {
                    esp_err_t err = apply_station(&trial_config);
                    if (err != ESP_OK) {
                        ESP_LOGE(TAG, "Trial apply failed: %s", esp_err_to_name(err));
                        rollback();
                    } else {
                        trial_state = GW_WIFI_CONNECTING;
                        deadline = esp_timer_get_time() + CONNECT_TIMEOUT_US;
                    }
                }
                break;
            case GW_WIFI_CONNECTING:
                if (now >= deadline) rollback();
                else if (network_ready(&trial_config)) {
                    trial_state = GW_WIFI_WAIT_CONFIRM;
                    deadline = now + CONFIRM_TIMEOUT_US;
                }
                break;
            case GW_WIFI_WAIT_CONFIRM:
                if (now >= deadline) rollback();
                break;
            default:
                break;
        }
        now = esp_timer_get_time();
        if (atomic_load(&connect_due) && !gateway_wifi_connected() &&
            now - last_attempt >= ((last_attempt>=0 && gateway_wifi_ap_client_count()>0)?15000000LL:RETRY_US)) {
            wifi_mode_t mode;
            if (esp_wifi_get_mode(&mode) == ESP_OK &&
                (mode == WIFI_MODE_STA || mode == WIFI_MODE_APSTA)) {
                last_attempt = now;
                atomic_store(&connect_due, false);
                esp_err_t err = esp_wifi_connect();
                if (err != ESP_OK) atomic_store(&connect_due, true);
            }
        }
        xSemaphoreGive(wifi_lock);
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

esp_err_t gateway_wifi_start(void) {
    if (atomic_load(&started)) return ESP_OK;
    /* Never erase the shared NVS partition automatically (steering trim). */
    esp_err_t err = wifi_store_init();
    if (err != ESP_OK) return err;
    if (wifi_store_load(&active_config) != ESP_OK ||
        !credentials_valid(&active_config)) {
        _Static_assert(sizeof(GATEWAY_WIFI_SSID) <= WIFI_SSID_SIZE, "SSID too long");
        _Static_assert(sizeof(GATEWAY_WIFI_PASSWORD) <= WIFI_PASSWORD_SIZE, "Password too long");
        memset(&active_config, 0, sizeof(active_config));
        memcpy(active_config.ssid, GATEWAY_WIFI_SSID, sizeof(GATEWAY_WIFI_SSID));
        memcpy(active_config.password, GATEWAY_WIFI_PASSWORD, sizeof(GATEWAY_WIFI_PASSWORD));
        ESP_LOGI(TAG, "Using build-time STA configuration");
    } else {
        ESP_LOGI(TAG, "Using saved STA configuration");
    }
    if (!credentials_valid(&active_config)) return ESP_ERR_INVALID_ARG;
    events = xEventGroupCreate();
    wifi_lock = xSemaphoreCreateMutex();
    if (!events || !wifi_lock) return ESP_ERR_NO_MEM;
    err = esp_netif_init(); if (err != ESP_OK) return err;
    err = esp_event_loop_create_default(); if (err != ESP_OK) return err;
    sta_netif = esp_netif_create_default_wifi_sta();
    ap_netif = esp_netif_create_default_wifi_ap();
    if (!sta_netif || !ap_netif) return ESP_ERR_NO_MEM;
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    cfg.ampdu_tx_enable = false;
    err = esp_wifi_init(&cfg); if (err != ESP_OK) return err;
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_events, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_events, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_LOST_IP, wifi_events, NULL));
    wifi_config_t sta_cfg;
    station_config(&sta_cfg, &active_config);
    wifi_config_t ap_cfg = softap_config();
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_cfg));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_cfg));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    atomic_store(&ap_active, true);
    if (xTaskCreate(wifi_worker, "wifi_worker", 4096, NULL, 3, NULL) != pdPASS) {
        (void)esp_wifi_stop();
        atomic_store(&ap_active, false);
        return ESP_ERR_NO_MEM;
    }
    atomic_store(&started, true);
    ESP_LOGI(TAG, "APSTA ready; SoftAP esp32_control");
    return ESP_OK;
}

esp_err_t gateway_wifi_trial_request(const wifi_credentials_t *config) {
    if (!credentials_valid(config)) return ESP_ERR_INVALID_ARG;
    if (!atomic_load(&started)) return ESP_ERR_INVALID_STATE;
    xSemaphoreTake(wifi_lock, portMAX_DELAY);
    if (!atomic_load(&ap_active) ||
        (trial_state != GW_WIFI_IDLE && trial_state != GW_WIFI_FAILED)) {
        xSemaphoreGive(wifi_lock);
        return ESP_ERR_INVALID_STATE;
    }
    trial_config = *config;
    deadline = esp_timer_get_time() + APPLY_DELAY_US;
    trial_state = GW_WIFI_PENDING;
    xSemaphoreGive(wifi_lock);
    return ESP_OK;
}

esp_err_t gateway_wifi_trial_confirm(void) {
    if (!atomic_load(&started)) return ESP_ERR_INVALID_STATE;
    xSemaphoreTake(wifi_lock, portMAX_DELAY);
    if (trial_state != GW_WIFI_WAIT_CONFIRM ||
        esp_timer_get_time() >= deadline || !network_ready(&trial_config)) {
        xSemaphoreGive(wifi_lock);
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t err = wifi_store_save(&trial_config);
    if (err == ESP_OK) {
        active_config = trial_config;
        memset(&trial_config, 0, sizeof(trial_config));
        trial_state = GW_WIFI_IDLE;
        deadline = 0;
        ESP_LOGI(TAG, "STA configuration saved");
    }
    xSemaphoreGive(wifi_lock);
    return err;
}

gateway_wifi_trial_state_t gateway_wifi_trial_state(void) {
    if (!atomic_load(&started)) return GW_WIFI_IDLE;
    xSemaphoreTake(wifi_lock, portMAX_DELAY);
    gateway_wifi_trial_state_t state = trial_state;
    xSemaphoreGive(wifi_lock);
    return state;
}

void gateway_wifi_get_info(char *ip, size_t ip_size, char *ssid, size_t ssid_size, int *rssi) {
    if (ip && ip_size) snprintf(ip, ip_size, "--");
    if (ssid && ssid_size) snprintf(ssid, ssid_size, "--");
    if (rssi) *rssi = 0;
    if (!gateway_wifi_connected()) return;
    esp_netif_ip_info_t inf = {0};
    if (ip && ip_size && esp_netif_get_ip_info(sta_netif, &inf) == ESP_OK)
        snprintf(ip, ip_size, IPSTR, IP2STR(&inf.ip));
    wifi_ap_record_t ap = {0};
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        if (ssid && ssid_size) snprintf(ssid, ssid_size, "%.32s", (const char *)ap.ssid);
        if (rssi) *rssi = ap.rssi;
    }
}

void gateway_wifi_set_ap_enabled(bool enabled) {
    if (!atomic_load(&started)) return;
    if (xSemaphoreTake(wifi_lock, 0) != pdTRUE) return;
    if ((trial_state != GW_WIFI_IDLE && trial_state != GW_WIFI_FAILED) ||
        enabled == atomic_load(&ap_active)) {
        xSemaphoreGive(wifi_lock);
        return;
    }
    esp_err_t err = esp_wifi_set_mode(enabled ? WIFI_MODE_APSTA : WIFI_MODE_STA);
    if (err == ESP_OK && enabled) {
        wifi_config_t cfg = softap_config();
        err = esp_wifi_set_config(WIFI_IF_AP, &cfg);
        if (err != ESP_OK) (void)esp_wifi_set_mode(WIFI_MODE_STA);
    }
    if (err == ESP_OK) atomic_store(&ap_active, enabled);
    else ESP_LOGW(TAG, "SoftAP mode change failed: %s", esp_err_to_name(err));
    xSemaphoreGive(wifi_lock);
}

bool gateway_wifi_ap_enabled(void) {
    return atomic_load(&ap_active);
}
