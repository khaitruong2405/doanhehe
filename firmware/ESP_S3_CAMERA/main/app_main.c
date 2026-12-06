#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "camera_capture.h"
#include "camera_http.h"
#include "wifi_station.h"

void app_main(void)
{
    ESP_LOGI("adas", "ESP-IDF camera: ESP32-S3 N16R8 / OV2640");
    // Production startup: initialize the real camera before publishing readiness.
    if (!camera_capture_init()) {
        ESP_LOGE("adas", "Camera failed to initialize; /health will report the error");
    }
    adas_wifi_start();
    bool http_ready = false;
    int64_t last_start = -5000000, last_log = 0;
    for (;;) {
        const int64_t now = esp_timer_get_time();
        adas_wifi_poll();
        if (adas_wifi_connected() && !http_ready && now - last_start >= 5000000) {
            last_start = now;
            http_ready = camera_http_start();
        }
        if (now - last_log >= 10000000) {
            last_log = now;
            camera_http_log_status();
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}
