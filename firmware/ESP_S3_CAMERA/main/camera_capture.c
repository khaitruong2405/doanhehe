#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_psram.h"
#include "camera_capture.h"
#include "board_pins.h"

static bool s_ready;
static esp_err_t s_error = ESP_FAIL;
static SemaphoreHandle_t s_mutex;
static const char *TAG = "adas_camera";

bool camera_capture_init(void)
{
    if (!esp_psram_is_initialized()) {
        s_error = ESP_ERR_NO_MEM;
        ESP_LOGE(TAG, "OPI PSRAM unavailable");
        return false;
    }
    s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) {
        s_error = ESP_ERR_NO_MEM;
        return false;
    }
    const camera_config_t config = {
        .pin_pwdn = CAMERA_PIN_PWDN, .pin_reset = CAMERA_PIN_RESET,
        .pin_xclk = CAMERA_PIN_XCLK, .pin_sccb_sda = CAMERA_PIN_SDA, .pin_sccb_scl = CAMERA_PIN_SCL,
        .pin_d0 = CAMERA_PIN_D0, .pin_d1 = CAMERA_PIN_D1, .pin_d2 = CAMERA_PIN_D2, .pin_d3 = CAMERA_PIN_D3,
        .pin_d4 = CAMERA_PIN_D4, .pin_d5 = CAMERA_PIN_D5, .pin_d6 = CAMERA_PIN_D6, .pin_d7 = CAMERA_PIN_D7,
        .pin_vsync = CAMERA_PIN_VSYNC, .pin_href = CAMERA_PIN_HREF, .pin_pclk = CAMERA_PIN_PCLK,
        .xclk_freq_hz = 20000000, .ledc_timer = LEDC_TIMER_0, .ledc_channel = LEDC_CHANNEL_0,
        .pixel_format = PIXFORMAT_JPEG, .frame_size = FRAMESIZE_QVGA,
        .jpeg_quality = 15, .fb_count = 2,
        .fb_location = CAMERA_FB_IN_PSRAM, .grab_mode = CAMERA_GRAB_LATEST,
    };
    s_error = esp_camera_init(&config);
    if (s_error != ESP_OK) {
        ESP_LOGE(TAG, "Init failed: %s", esp_err_to_name(s_error));
        return false;
    }
    sensor_t *sensor = esp_camera_sensor_get();
    if (!sensor || sensor->id.PID != OV2640_PID) {
        s_error = ESP_ERR_NOT_SUPPORTED;
        esp_camera_deinit();
        ESP_LOGE(TAG, "Expected OV2640 sensor");
        return false;
    }
    sensor->set_whitebal(sensor, 1);
    sensor->set_awb_gain(sensor, 1);
    sensor->set_exposure_ctrl(sensor, 1);
    sensor->set_ae_level(sensor, -1);
    sensor->set_gain_ctrl(sensor, 1);
    sensor->set_bpc(sensor, 1);
    sensor->set_wpc(sensor, 1);
    sensor->set_lenc(sensor, 1);
    for (int i = 0; i < 4; ++i) {
        camera_fb_t *frame = esp_camera_fb_get();
        if (frame) esp_camera_fb_return(frame);
        vTaskDelay(pdMS_TO_TICKS(60));
    }
    s_ready = true;
    ESP_LOGI(TAG, "OV2640 ready, VGA 640x480, PSRAM=%u bytes", (unsigned)esp_psram_get_size());
    return true;
}

bool camera_capture_ready(void) { return s_ready; }
esp_err_t camera_capture_error(void) { return s_error; }

camera_fb_t *camera_capture_get(void)
{
    if (!s_ready || xSemaphoreTake(s_mutex, pdMS_TO_TICKS(1000)) != pdTRUE) return NULL;
    camera_fb_t *frame = esp_camera_fb_get();
    if (!frame) xSemaphoreGive(s_mutex);
    return frame;
}

void camera_capture_release(camera_fb_t *frame)
{
    if (frame) {
        esp_camera_fb_return(frame);
        xSemaphoreGive(s_mutex);
    }
}
