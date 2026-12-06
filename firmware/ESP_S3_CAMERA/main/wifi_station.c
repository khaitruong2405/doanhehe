
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/semphr.h"

#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_system.h"

#include "wifi_station.h"
#include "wifi_store.h"
#include "adas_wifi_config.h"


/* ==================================================
 * CONFIGURATION
 * ================================================== */

#define CONNECTED_BIT BIT0
#define STOPPED_BIT   BIT1

#define RECONNECT_INTERVAL_US    5000000LL
#define WIFI_APPLY_DELAY_US       2000000LL
#define WIFI_CONNECT_TIMEOUT_US 30000000LL
#define WIFI_CONFIRM_TIMEOUT_US 90000000LL

static const char *TAG = "adas_wifi";


/* ==================================================
 * WIFI VARIABLES
 * ================================================== */

static EventGroupHandle_t s_events;

static esp_netif_t *s_netif;

static atomic_bool s_connect_due = false;

static int64_t s_last_attempt =
    -RECONNECT_INTERVAL_US;

static bool s_store_ready = false;


/* ==================================================
 * RUNTIME WIFI SWITCHING VARIABLES
 * ================================================== */

static SemaphoreHandle_t s_trial_lock;

static wifi_credentials_t s_trial_config = {0};

static wifi_trial_state_t s_trial_state =
    WIFI_TRIAL_IDLE;

static int64_t s_trial_deadline = 0;


/* ==================================================
 * WIFI EVENT HANDLER
 * ================================================== */

static void wifi_event(
    void *arg,
    esp_event_base_t base,
    int32_t id,
    void *data
)
{
    (void)arg;

    if (base == WIFI_EVENT &&
        id == WIFI_EVENT_STA_STOP) {

        xEventGroupClearBits(
            s_events,
            CONNECTED_BIT
        );

        atomic_store(&s_connect_due, false);

        xEventGroupSetBits(
            s_events,
            STOPPED_BIT
        );
    }

    else if (base == WIFI_EVENT &&
             id == WIFI_EVENT_STA_START) {

        xEventGroupClearBits(
            s_events,
            CONNECTED_BIT | STOPPED_BIT
        );

        atomic_store(&s_connect_due, true);
    }

    else if (base == WIFI_EVENT &&
             id == WIFI_EVENT_STA_DISCONNECTED) {

        xEventGroupClearBits(
            s_events,
            CONNECTED_BIT
        );

        const wifi_event_sta_disconnected_t *event =
            data;

        ESP_LOGW(
            TAG,
            "Disconnected (reason=%u); reconnecting",
            event->reason
        );

        atomic_store(&s_connect_due, true);
    }

    else if (base == IP_EVENT &&
             id == IP_EVENT_STA_LOST_IP) {

        xEventGroupClearBits(
            s_events,
            CONNECTED_BIT
        );

        atomic_store(&s_connect_due, true);
    }

    else if (base == IP_EVENT &&
             id == IP_EVENT_STA_GOT_IP) {

        const ip_event_got_ip_t *event = data;

        atomic_store(&s_connect_due, false);

        xEventGroupSetBits(
            s_events,
            CONNECTED_BIT
        );

        esp_wifi_set_ps(WIFI_PS_NONE);

        ESP_LOGI(
            TAG,
            "Connected, IP=" IPSTR
            "; /health :80, /stream :81",
            IP2STR(&event->ip_info.ip)
        );
    }
}


/* ==================================================
 * VALIDATE WIFI CREDENTIALS
 * ================================================== */

static bool trial_config_valid(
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

    size_t pass_len = strnlen(
        config->password,
        WIFI_PASSWORD_SIZE
    );

    if (ssid_len < 1 || ssid_len > 32) {
        return false;
    }

    if (pass_len < 8 || pass_len > 63) {
        return false;
    }

    for (size_t i = 0; i < pass_len; i++) {

        unsigned char c = config->password[i];

        if (c < 32 || c > 126) {
            return false;
        }
    }

    return true;
}


/* ==================================================
 * LOAD WIFI CONFIGURATION
 * ================================================== */

static void load_wifi_credentials(
    wifi_credentials_t *credentials
)
{
    memset(
        credentials,
        0,
        sizeof(*credentials)
    );

    esp_err_t err = wifi_store_init();

    s_store_ready = (err == ESP_OK);

    if (s_store_ready) {

        err = wifi_store_load(credentials);

        if (err == ESP_OK) {

            ESP_LOGI(
                TAG,
                "Using Wi-Fi credentials from NVS"
            );

            return;
        }
    }

    ESP_LOGW(
        TAG,
        "Using default Wi-Fi credentials"
    );

    _Static_assert(
        sizeof(ADAS_WIFI_SSID) <= WIFI_SSID_SIZE,
        "SSID too long"
    );

    _Static_assert(
        sizeof(ADAS_WIFI_PASSWORD)
            <= WIFI_PASSWORD_SIZE,
        "Password too long"
    );

    memset(
        credentials,
        0,
        sizeof(*credentials)
    );

    memcpy(
        credentials->ssid,
        ADAS_WIFI_SSID,
        sizeof(ADAS_WIFI_SSID)
    );

    memcpy(
        credentials->password,
        ADAS_WIFI_PASSWORD,
        sizeof(ADAS_WIFI_PASSWORD)
    );
}


/* ==================================================
 * CREATE STATION CONFIGURATION
 * ================================================== */

static void build_station_config(
    wifi_config_t *station,
    const wifi_credentials_t *credentials
)
{
    memset(
        station,
        0,
        sizeof(*station)
    );

    memcpy(
        station->sta.ssid,
        credentials->ssid,
        strlen(credentials->ssid)
    );

    memcpy(
        station->sta.password,
        credentials->password,
        strlen(credentials->password)
    );

    station->sta.threshold.authmode =
        WIFI_AUTH_WPA2_PSK;

    station->sta.pmf_cfg.capable = true;

    station->sta.pmf_cfg.required = false;
}


/* ==================================================
 * START WIFI STATION
 * ================================================== */

void adas_wifi_start(void)
{
    wifi_credentials_t credentials = {0};

    load_wifi_credentials(&credentials);

    s_events = xEventGroupCreate();

    assert(s_events);

    s_trial_lock = xSemaphoreCreateMutex();

    assert(s_trial_lock);


    /* Initialize network interface */

    ESP_ERROR_CHECK(
        esp_netif_init()
    );

    ESP_ERROR_CHECK(
        esp_event_loop_create_default()
    );

    s_netif =
        esp_netif_create_default_wifi_sta();

    assert(s_netif);


    /* Generate unique hostname */

    uint8_t mac[6];

    ESP_ERROR_CHECK(
        esp_read_mac(mac, ESP_MAC_WIFI_STA)
    );

    char hostname[32];

    snprintf(
        hostname,
        sizeof(hostname),
        "adas-s3-%02x%02x%02x",
        mac[3],
        mac[4],
        mac[5]
    );

    ESP_ERROR_CHECK(
        esp_netif_set_hostname(
            s_netif,
            hostname
        )
    );


    /* Initialize Wi-Fi driver */

    wifi_init_config_t init =
        WIFI_INIT_CONFIG_DEFAULT();

    /*
     * Wi-Fi credentials are managed
     * by the custom wifi_store module.
     */

    init.nvs_enable = 0;

    /*
     * Preserve the existing camera
     * Wi-Fi performance configuration.
     */

    init.ampdu_tx_enable = 0;

    ESP_ERROR_CHECK(
        esp_wifi_init(&init)
    );

    ESP_ERROR_CHECK(
        esp_wifi_set_storage(
            WIFI_STORAGE_RAM
        )
    );


    /* Register Wi-Fi events */

    ESP_ERROR_CHECK(
        esp_event_handler_register(
            WIFI_EVENT,
            ESP_EVENT_ANY_ID,
            wifi_event,
            NULL
        )
    );

    ESP_ERROR_CHECK(
        esp_event_handler_register(
            IP_EVENT,
            ESP_EVENT_ANY_ID,
            wifi_event,
            NULL
        )
    );


    /* Configure Wi-Fi station */

    wifi_config_t station = {0};

    build_station_config(
        &station,
        &credentials
    );

    ESP_ERROR_CHECK(
        esp_wifi_set_mode(WIFI_MODE_STA)
    );

    ESP_ERROR_CHECK(
        esp_wifi_set_config(
            WIFI_IF_STA,
            &station
        )
    );

    ESP_ERROR_CHECK(
        esp_wifi_start()
    );

    ESP_ERROR_CHECK(
        esp_wifi_set_ps(WIFI_PS_NONE)
    );

    ESP_LOGI(
        TAG,
        "Connecting to %s, DHCP enabled",
        credentials.ssid
    );
}


/* ==================================================
 * REQUEST WIFI SWITCHING
 * ================================================== */

esp_err_t adas_wifi_trial_request(
    const wifi_credentials_t *config
)
{
    if (!trial_config_valid(config)) {

        return ESP_ERR_INVALID_ARG;
    }

    if (!s_trial_lock || !s_store_ready) {

        return ESP_ERR_INVALID_STATE;
    }

    xSemaphoreTake(
        s_trial_lock,
        portMAX_DELAY
    );

    if (s_trial_state != WIFI_TRIAL_IDLE ||
        !adas_wifi_connected()) {

        xSemaphoreGive(s_trial_lock);

        return ESP_ERR_INVALID_STATE;
    }

    s_trial_config = *config;

    s_trial_state = WIFI_TRIAL_PENDING;

    s_trial_deadline =
        esp_timer_get_time() +
        WIFI_APPLY_DELAY_US;

    xSemaphoreGive(s_trial_lock);

    ESP_LOGI(
        TAG,
        "Wi-Fi trial requested"
    );

    return ESP_OK;
}


/* ==================================================
 * APPLY TEMPORARY WIFI CONFIGURATION
 * ================================================== */

static esp_err_t trial_apply(void)
{
    wifi_config_t station = {0};

    build_station_config(
        &station,
        &s_trial_config
    );

    atomic_store(&s_connect_due, false);

    xEventGroupClearBits(
        s_events,
        CONNECTED_BIT | STOPPED_BIT
    );


    /* Stop the current Wi-Fi connection */

    esp_err_t err = esp_wifi_stop();

    if (err != ESP_OK) {

        return err;
    }


    /* Wait until the driver has stopped */

    EventBits_t bits = xEventGroupWaitBits(
        s_events,
        STOPPED_BIT,
        pdTRUE,
        pdTRUE,
        pdMS_TO_TICKS(2000)
    );

    if (!(bits & STOPPED_BIT)) {

        return ESP_ERR_TIMEOUT;
    }


    /* Apply the new configuration in RAM */

    err = esp_wifi_set_config(
        WIFI_IF_STA,
        &station
    );

    if (err != ESP_OK) {

        return err;
    }

    atomic_store(&s_connect_due, false);

    s_last_attempt =
        -RECONNECT_INTERVAL_US;


    /* Restart Wi-Fi station */

    err = esp_wifi_start();

    if (err != ESP_OK) {

        return err;
    }

    ESP_LOGI(
        TAG,
        "Testing new Wi-Fi configuration"
    );

    return ESP_OK;
}


/* ==================================================
 * CHECK NEW NETWORK
 * ================================================== */

static bool trial_network_ready(void)
{
    if (!adas_wifi_connected()) {

        return false;
    }

    wifi_ap_record_t ap = {0};

    if (esp_wifi_sta_get_ap_info(&ap)
        != ESP_OK) {

        return false;
    }

    size_t actual_len = strnlen(
        (const char *)ap.ssid,
        sizeof(ap.ssid)
    );

    size_t expected_len =
        strlen(s_trial_config.ssid);

    if (actual_len != expected_len ||
        memcmp(
            ap.ssid,
            s_trial_config.ssid,
            expected_len
        ) != 0) {

        return false;
    }


    /* Verify DHCP IP address */

    esp_netif_ip_info_t info = {0};

    if (esp_netif_get_ip_info(
            s_netif,
            &info
        ) != ESP_OK) {

        return false;
    }

    return info.ip.addr != 0;
}


/* ==================================================
 * ROLLBACK TO PREVIOUS WIFI
 * ================================================== */

static void trial_rollback(void)
{
    ESP_LOGW(
        TAG,
        "Wi-Fi trial failed. Restoring previous configuration."
    );

    /*
     * New credentials have not been
     * committed to NVS.
     *
     * Restart the ESP32 to restore
     * the previous boot configuration.
     */

    esp_restart();
}


/* ==================================================
 * CONFIRM AND SAVE NEW WIFI
 * ================================================== */

esp_err_t adas_wifi_trial_confirm(void)
{
    if (!s_trial_lock || !s_store_ready) {

        return ESP_ERR_INVALID_STATE;
    }

    xSemaphoreTake(
        s_trial_lock,
        portMAX_DELAY
    );

    if (s_trial_state != WIFI_TRIAL_WAIT_CONFIRM ||
        esp_timer_get_time() >= s_trial_deadline ||
        !trial_network_ready()) {

        xSemaphoreGive(s_trial_lock);

        return ESP_ERR_INVALID_STATE;
    }


    /* Save confirmed credentials to NVS */

    esp_err_t err =
        wifi_store_save(&s_trial_config);

    if (err == ESP_OK) {

        memset(
            &s_trial_config,
            0,
            sizeof(s_trial_config)
        );

        s_trial_state = WIFI_TRIAL_IDLE;

        s_trial_deadline = 0;

        ESP_LOGI(
            TAG,
            "New Wi-Fi configuration confirmed and saved"
        );

    } else {

        ESP_LOGE(
            TAG,
            "NVS save failed: %s",
            esp_err_to_name(err)
        );
    }

    xSemaphoreGive(s_trial_lock);

    return err;
}


/* ==================================================
 * GET CURRENT TRIAL STATE
 * ================================================== */

wifi_trial_state_t adas_wifi_trial_state(void)
{
    if (!s_trial_lock) {

        return WIFI_TRIAL_IDLE;
    }

    xSemaphoreTake(
        s_trial_lock,
        portMAX_DELAY
    );

    wifi_trial_state_t state =
        s_trial_state;

    xSemaphoreGive(s_trial_lock);

    return state;
}


/* ==================================================
 * WIFI STATE MACHINE AND AUTO RECONNECT
 * ================================================== */

void adas_wifi_poll(void)
{
    const int64_t now =
        esp_timer_get_time();

    if (!s_trial_lock) {

        return;
    }

    xSemaphoreTake(
        s_trial_lock,
        portMAX_DELAY
    );

    switch (s_trial_state) {


        /* ------------------------------------------
         * Pending network change
         * ------------------------------------------ */

        case WIFI_TRIAL_PENDING:

            if (now >= s_trial_deadline) {

                esp_err_t err = trial_apply();

                if (err != ESP_OK) {

                    ESP_LOGE(
                        TAG,
                        "Wi-Fi apply failed: %s",
                        esp_err_to_name(err)
                    );

                    trial_rollback();
                }

                s_trial_state =
                    WIFI_TRIAL_CONNECTING;

                s_trial_deadline =
                    esp_timer_get_time() +
                    WIFI_CONNECT_TIMEOUT_US;
            }

            break;


        /* ------------------------------------------
         * Connecting to new network
         * ------------------------------------------ */

        case WIFI_TRIAL_CONNECTING:

            if (now >= s_trial_deadline) {

                ESP_LOGW(
                    TAG,
                    "Wi-Fi connection timeout"
                );

                trial_rollback();

            } else if (trial_network_ready()) {

                s_trial_state =
                    WIFI_TRIAL_WAIT_CONFIRM;

                s_trial_deadline =
                    now + WIFI_CONFIRM_TIMEOUT_US;

                ESP_LOGI(
                    TAG,
                    "New network connected. Waiting for confirmation."
                );
            }

            break;


        /* ------------------------------------------
         * Waiting for laptop confirmation
         * ------------------------------------------ */

        case WIFI_TRIAL_WAIT_CONFIRM:

            if (now >= s_trial_deadline) {

                ESP_LOGW(
                    TAG,
                    "Wi-Fi confirmation timeout"
                );

                trial_rollback();
            }

            break;


        /* ------------------------------------------
         * Normal operation
         * ------------------------------------------ */

        case WIFI_TRIAL_IDLE:
        default:

            break;
    }


    /* Existing automatic reconnect mechanism */

    const int64_t reconnect_now =
        esp_timer_get_time();

    if (atomic_load(&s_connect_due) &&
        !adas_wifi_connected() &&
        reconnect_now - s_last_attempt >=
            RECONNECT_INTERVAL_US) {

        s_last_attempt = reconnect_now;

        esp_err_t err = esp_wifi_connect();

        if (err != ESP_OK) {

            ESP_LOGW(
                TAG,
                "Connect request: %s",
                esp_err_to_name(err)
            );
        }
    }

    xSemaphoreGive(s_trial_lock);
}


/* ==================================================
 * CONNECTION STATUS
 * ================================================== */

bool adas_wifi_connected(void)
{
    return s_events &&
           (xEventGroupGetBits(s_events)
                & CONNECTED_BIT);
}


/* ==================================================
 * GET CURRENT IP ADDRESS
 * ================================================== */

void adas_wifi_get_ip(
    char *buffer,
    size_t size
)
{
    if (buffer == NULL || size == 0) {

        return;
    }

    esp_netif_ip_info_t info = {0};

    if (s_netif && adas_wifi_connected()) {

        esp_netif_get_ip_info(
            s_netif,
            &info
        );
    }

    snprintf(
        buffer,
        size,
        IPSTR,
        IP2STR(&info.ip)
    );
}
