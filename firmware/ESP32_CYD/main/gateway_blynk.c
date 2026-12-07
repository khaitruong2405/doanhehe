#include "gateway_blynk.h"
#include "gateway_wifi.h"
#include "gateway_uart.h"
#include "gateway_state.h"
#include "cloud_retry.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "cJSON.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

#define BLYNK_TOKEN "2i__EQStKJIF1AIsIKzLaSaIdtv06YrH"
#define BLYNK_SERVER "http://blynk.cloud"

static const char *TAG = "GW_BLYNK";
static bool blynk_connected = false;

// Blynk state
static int g_mode = 0;       // V0: 0 Manual, 1 Auto
static int g_speed = 0;      // V1: 0..100
static int g_dir = 0;        // V2: 0 Stop, 1 Forward, 2 Back, 3 Left, 4 Right
static int g_stop = 0;       // V3: 0 Normal, 1 Emergency Stop
static int g_last_sent_dist = -1;

static esp_err_t http_event_handler(esp_http_client_event_t *evt) {
    return ESP_OK;
}

// Update pin value on Blynk Cloud
static bool blynk_update_pin(const char *pin, int val) {
    char url[160];
    snprintf(url, sizeof(url), "%s/external/api/update?token=%s&%s=%d",
             BLYNK_SERVER, BLYNK_TOKEN, pin, val);

    esp_http_client_config_t config = {
        .url = url,
        .method = HTTP_METHOD_GET,
        .timeout_ms = 3000,
        .event_handler = http_event_handler,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) return false;

    esp_err_t err = esp_http_client_perform(client);
    int status = esp_http_client_get_status_code(client);
    esp_http_client_cleanup(client);

    return (err == ESP_OK && (status == 200 || status == 302));
}

// Fetch all input pins (V0, V1, V2, V3) in one call
static bool blynk_fetch_inputs(int *out_mode, int *out_speed, int *out_dir, int *out_stop) {
    char url[200];
    snprintf(url, sizeof(url), "%s/external/api/get?token=%s&V0&V1&V2&V3",
             BLYNK_SERVER, BLYNK_TOKEN);

    char response_buffer[256] = {0};
    esp_http_client_config_t config = {
        .url = url,
        .method = HTTP_METHOD_GET,
        .timeout_ms = 4000,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) return false;

    esp_err_t err = esp_http_client_open(client, 0);
    if (err != ESP_OK) {
        esp_http_client_cleanup(client);
        return false;
    }

    int content_length = esp_http_client_fetch_headers(client);
    (void)content_length;
    int read_len = esp_http_client_read(client, response_buffer, sizeof(response_buffer) - 1);
    esp_http_client_cleanup(client);

    if (read_len <= 0) return false;
    response_buffer[read_len] = 0;

    // Response can be JSON like: {"V0":0,"V1":30,"V2":1,"V3":0}
    cJSON *json = cJSON_Parse(response_buffer);
    if (json) {
        cJSON *v0 = cJSON_GetObjectItem(json, "V0");
        cJSON *v1 = cJSON_GetObjectItem(json, "V1");
        cJSON *v2 = cJSON_GetObjectItem(json, "V2");
        cJSON *v3 = cJSON_GetObjectItem(json, "V3");

        if (v0) *out_mode = (v0->type == cJSON_Number) ? v0->valueint : atoi(v0->valuestring);
        if (v1) *out_speed = (v1->type == cJSON_Number) ? v1->valueint : atoi(v1->valuestring);
        if (v2) *out_dir = (v2->type == cJSON_Number) ? v2->valueint : atoi(v2->valuestring);
        if (v3) *out_stop = (v3->type == cJSON_Number) ? v3->valueint : atoi(v3->valuestring);

        cJSON_Delete(json);
        return true;
    }

    return false;
}

static void send_car_command(int mode, int speed, int dir, int stop_flag) {
    char cmd[48];
    if (stop_flag == 1) {
        gateway_uart_send("STOP\n");
        ESP_LOGW(TAG, "Sent UART: STOP");
        return;
    }

    /* Web CYD owns motion in this AEB test release. Legacy cloud may STOP
     * but cannot inject a stale drive command after a test has ended. */
#ifndef BLYNK_LEGACY_MOTION
#define BLYNK_LEGACY_MOTION 0
#endif
#if !BLYNK_LEGACY_MOTION
    (void)mode; (void)speed; (void)dir; (void)cmd;
    return;
#endif
    if (mode == 1) {
        // Mode 1: Tu dong / Auto Cruise
        // Gui van toc V:<speed> de STM32 tu duy tri va tu ne vat can bang cam bien sieu am
        snprintf(cmd, sizeof(cmd), "V:%d\n", speed);
        gateway_uart_send(cmd);
        ESP_LOGI(TAG, "Sent Auto UART: %s", cmd);
    } else {
        // Mode 0: Thu cong / Manual Drive
        // D-Pad V2: 0 Stop, 1 Forward, 2 Back, 3 Left, 4 Right
        int left = 0, right = 0;
        switch (dir) {
            case 1: // Tien
                left = speed;
                right = speed;
                break;
            case 2: // Lui
                left = -speed;
                right = -speed;
                break;
            case 3: // Re trai
                left = -speed;
                right = speed;
                break;
            case 4: // Re phai
                left = speed;
                right = -speed;
                break;
            case 0: // Dung
            default:
                left = 0;
                right = 0;
                break;
        }
        snprintf(cmd, sizeof(cmd), "M:%d,%d\n", left, right);
        gateway_uart_send(cmd);
        ESP_LOGI(TAG, "Sent Manual UART: %s", cmd);
    }
}

static void blynk_worker_task(void *pvParameters) {
    (void)pvParameters;
    ESP_LOGI(TAG, "Blynk IoT worker task started");

    int prev_mode = -1;
    int prev_speed = -1;
    int prev_dir = -1;
    int prev_stop = -1;
    int poll_count = 0;
    unsigned failures=0;bool local_paused=false,memory_paused=false;

    while (1) {
        if(gateway_wifi_ap_client_count()>0) {
            if(!local_paused)ESP_LOGI(TAG,"Cloud paused: local SoftAP client has priority");
            local_paused=true;blynk_connected=false;
            vTaskDelay(pdMS_TO_TICKS(1000));continue;
        }
        local_paused=false;
        if (!gateway_wifi_connected()) {
            blynk_connected = false;
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        size_t free_bytes=heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
        size_t largest=heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT);
        if(cloud_memory_low(free_bytes,largest)) {
            if(!memory_paused)ESP_LOGW(TAG,"Cloud paused: free=%u largest=%u",(unsigned)free_bytes,(unsigned)largest);
            memory_paused=true;blynk_connected=false;vTaskDelay(pdMS_TO_TICKS(5000));continue;
        }
        memory_paused=false;
        int cur_mode = g_mode;
        int cur_speed = g_speed;
        int cur_dir = g_dir;
        int cur_stop = g_stop;

        // Poll datastreams V0..V3 tu Blynk
        if (blynk_fetch_inputs(&cur_mode, &cur_speed, &cur_dir, &cur_stop)) {
            blynk_connected = true;failures=0;

            // Kiem tra co su thay doi lenh tu nguoi dung khong
            if (cur_mode != prev_mode || cur_speed != prev_speed ||
                cur_dir != prev_dir || cur_stop != prev_stop) {

                g_mode = cur_mode;
                g_speed = cur_speed;
                g_dir = cur_dir;
                g_stop = cur_stop;

                ESP_LOGI(TAG, "Blynk Update -> Mode:%d, Speed:%d, Dir:%d, Stop:%d",
                         g_mode, g_speed, g_dir, g_stop);

                send_car_command(g_mode, g_speed, g_dir, g_stop);

                prev_mode = cur_mode;
                prev_speed = cur_speed;
                prev_dir = cur_dir;
                prev_stop = cur_stop;
            }
        } else {
            blynk_connected = false;
            if(failures<6)failures++;
            ESP_LOGW(TAG,"Cloud unavailable; retry in %lu ms, free=%u largest=%u",(unsigned long)cloud_retry_ms(failures),(unsigned)free_bytes,(unsigned)largest);
        }

        // Dinh ky 1 giay (khoang 5 vong poll), cap nhat khoang cach V4 tu F103 len Blynk
        poll_count++;
        if (blynk_connected && poll_count >= 5) {
            poll_count = 0;
            gateway_snapshot_t snap;
            gateway_state_snapshot(&snap);
            if (snap.distance_valid && snap.distance_cm != g_last_sent_dist) {
                if (blynk_update_pin("V4", snap.distance_cm)) {
                    g_last_sent_dist = snap.distance_cm;
                }
            }
        }

        vTaskDelay(pdMS_TO_TICKS(cloud_retry_ms(failures))); /* 5Hz healthy, bounded backoff on failure. */
    }
}

esp_err_t gateway_blynk_start(void) {
    BaseType_t ret = xTaskCreatePinnedToCore(blynk_worker_task, "blynk_task", 6144, NULL, 2, NULL, 0);
    return (ret == pdPASS) ? ESP_OK : ESP_FAIL;
}

bool gateway_blynk_is_connected(void) {
    return blynk_connected;
}
