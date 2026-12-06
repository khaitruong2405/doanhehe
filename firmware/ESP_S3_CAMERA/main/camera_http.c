
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

#include "cJSON.h"

#include "esp_heap_caps.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_psram.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"

#include "lwip/sockets.h"
#include "lwip/tcp.h"

#include "camera_capture.h"
#include "camera_http.h"

#include "wifi_station.h"
#include "wifi_http.h"
#include "wifi_https.h"


/* ==================================================
 * CONFIGURATION
 * ================================================== */

#define PACKET_CAPACITY (256 * 1024)
#define PREVIEW_CAPACITY (128 * 1024)
#define PREVIEW_INTERVAL_US 180000
#define PREVIEW_MAX_AGE_US 800000

static const char *TAG = "adas_http";

static httpd_handle_t s_control = NULL;
static httpd_handle_t s_stream = NULL;

static atomic_bool s_ready;
static atomic_bool s_streaming;

static atomic_uint s_frames;
static atomic_uint s_bytes;
static atomic_uint s_capture_us;
static atomic_uint s_send_us;
static atomic_uint s_errors;

/* Last JPEG from the laptop stream. Only copy under the lock; never send
 * across the network while holding it. */
static SemaphoreHandle_t s_preview_lock;
static uint8_t *s_preview;
static size_t s_preview_size;
static int64_t s_preview_time;

static void preview_store(const camera_fb_t *frame)
{
    if (!s_preview || frame->len > PREVIEW_CAPACITY ||
        xSemaphoreTake(s_preview_lock, 0) != pdTRUE) {
        return;
    }
    int64_t now = esp_timer_get_time();
    if (!s_preview_size || now - s_preview_time >= PREVIEW_INTERVAL_US) {
        memcpy(s_preview, frame->buf, frame->len);
        s_preview_size = frame->len;
        s_preview_time = now;
    }
    xSemaphoreGive(s_preview_lock);
}



/* ==================================================
 * CAMERA STATUS JSON
 * ================================================== */

static char *status_json(void)
{
    cJSON *json = cJSON_CreateObject();

    if (!json)
        return NULL;

    wifi_ap_record_t ap = {0};

    const bool wifi = adas_wifi_connected();

    if (wifi)
        esp_wifi_sta_get_ap_info(&ap);

    wifi_ps_type_t ps = WIFI_PS_NONE;

    esp_wifi_get_ps(&ps);

    char ip[16] = {0};

    adas_wifi_get_ip(ip, sizeof(ip));

    cJSON_AddStringToObject(
        json, "firmware", "camera-adas-idf-v1"
    );

    cJSON_AddStringToObject(
        json, "device", "esp32s3-cam"
    );

    cJSON_AddStringToObject(
        json, "framework", "ESP-IDF"
    );

    cJSON_AddBoolToObject(
        json,
        "camera_ready",
        camera_capture_ready() &&
        atomic_load(&s_ready)
    );

    cJSON_AddBoolToObject(
        json,
        "camera_initialized",
        camera_capture_ready()
    );

    cJSON_AddNumberToObject(
        json,
        "camera_init_error",
        camera_capture_error()
    );

    cJSON_AddBoolToObject(
        json,
        "streaming",
        atomic_load(&s_streaming)
    );

    cJSON_AddStringToObject(
        json, "ip", ip
    );

    cJSON_AddStringToObject(
        json,
        "sensor",
        camera_capture_ready()
        ? "OV2640"
        : "unavailable"
    );

    cJSON_AddNumberToObject(
        json,
        "width",
        camera_capture_ready()
        ? ADAS_CAMERA_WIDTH
        : 0
    );

    cJSON_AddNumberToObject(
        json,
        "height",
        camera_capture_ready()
        ? ADAS_CAMERA_HEIGHT
        : 0
    );

    cJSON_AddNumberToObject(
        json,
        "quality",
        ADAS_CAMERA_QUALITY
    );

    cJSON_AddNumberToObject(
        json,
        "frames",
        atomic_load(&s_frames)
    );

    cJSON_AddNumberToObject(
        json,
        "jpeg_bytes",
        atomic_load(&s_bytes)
    );

    cJSON_AddNumberToObject(
        json,
        "capture_ms",
        atomic_load(&s_capture_us) / 1000.0
    );

    cJSON_AddNumberToObject(
        json,
        "send_ms",
        atomic_load(&s_send_us) / 1000.0
    );

    cJSON_AddNumberToObject(
        json,
        "capture_errors",
        atomic_load(&s_errors)
    );

    cJSON_AddBoolToObject(
        json, "wifi_connected", wifi
    );

    cJSON_AddNumberToObject(
        json, "wifi_rssi", ap.rssi
    );

    cJSON_AddNumberToObject(
        json, "wifi_channel", ap.primary
    );

    cJSON_AddNumberToObject(
        json, "wifi_ps", ps
    );

    cJSON_AddNumberToObject(
        json,
        "psram_bytes",
        esp_psram_get_size()
    );

    cJSON_AddNumberToObject(
        json,
        "free_heap_bytes",
        esp_get_free_heap_size()
    );

    cJSON_AddNumberToObject(
        json,
        "internal_heap_bytes",
        heap_caps_get_free_size(
            MALLOC_CAP_INTERNAL |
            MALLOC_CAP_8BIT
        )
    );

    cJSON_AddNumberToObject(
        json,
        "internal_heap_min_bytes",
        heap_caps_get_minimum_free_size(
            MALLOC_CAP_INTERNAL |
            MALLOC_CAP_8BIT
        )
    );

    cJSON_AddNumberToObject(
        json,
        "cpu_mhz",
        CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ
    );

    cJSON_AddNumberToObject(
        json,
        "tcp_send_buffer_bytes",
        CONFIG_LWIP_TCP_SND_BUF_DEFAULT
    );

    cJSON_AddNumberToObject(
        json,
        "uptime_ms",
        esp_timer_get_time() / 1000
    );

    /* New HTTPS status */

    cJSON_AddBoolToObject(
        json,
        "wifi_https_ready",
        wifi_https_ready()
    );

    cJSON_AddNumberToObject(
        json,
        "https_port",
        443
    );

    char *text =
        cJSON_PrintUnformatted(json);

    cJSON_Delete(json);

    return text;
}


/* ==================================================
 * SERVICE UNAVAILABLE
 * ================================================== */

static esp_err_t unavailable(
    httpd_req_t *request,
    const char *message
)
{
    httpd_resp_set_status(
        request,
        "503 Service Unavailable"
    );

    httpd_resp_set_hdr(
        request,
        "Cache-Control",
        "no-store"
    );

    return httpd_resp_sendstr(
        request,
        message
    );
}


/* ==================================================
 * GET /health
 * ================================================== */

static esp_err_t health_handler(
    httpd_req_t *request
)
{
    char *text = status_json();

    if (!text) {

        return unavailable(
            request,
            "Status memory unavailable"
        );
    }

    httpd_resp_set_type(
        request,
        "application/json"
    );

    httpd_resp_set_hdr(
        request,
        "Cache-Control",
        "no-store"
    );

    const esp_err_t error =
        httpd_resp_sendstr(
            request,
            text
        );

    cJSON_free(text);

    return error;
}


/* ==================================================
 * GET /
 * ================================================== */

static esp_err_t root_handler(
    httpd_req_t *request
)
{
    httpd_resp_set_type(
        request,
        "text/plain"
    );

    return httpd_resp_sendstr(
        request,

        "ADAS ESP-IDF Camera\n"

        "Health :80/health\n"

        "JPEG :80/capture\n"

        "MJPEG :81/stream\n"

        "Wi-Fi Status :80/api/wifi/status\n"

        "Secure Wi-Fi API :443\n"
    );
}


/* ==================================================
 * GET /capture
 * ================================================== */

static esp_err_t preview_capture(httpd_req_t *request)
{
    if (!s_preview) {
        return unavailable(request, "Stream active; preview buffer unavailable");
    }

    uint8_t *copy = heap_caps_malloc(PREVIEW_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!copy) {
        return unavailable(request, "Stream active; preview memory busy");
    }
    size_t length = 0;
    if (xSemaphoreTake(s_preview_lock, pdMS_TO_TICKS(10)) == pdTRUE) {
        if (s_preview_size && esp_timer_get_time() - s_preview_time <= PREVIEW_MAX_AGE_US) {
            length = s_preview_size;
            memcpy(copy, s_preview, length);
        }
        xSemaphoreGive(s_preview_lock);
    }

    esp_err_t result;
    if (length) {
        httpd_resp_set_type(request, "image/jpeg");
        httpd_resp_set_hdr(request, "Cache-Control", "no-store");
        result = httpd_resp_send(request, (const char *)copy, length);
    } else {
        result = unavailable(request, "Stream active; waiting for a recent JPEG");
    }
    heap_caps_free(copy);
    return result;
}

static esp_err_t capture_handler(
    httpd_req_t *request
)
{
    if (atomic_load(&s_streaming)) {
        return preview_capture(request);
    }

    camera_fb_t *frame =
        camera_capture_get();

    if (!frame) {

        return unavailable(
            request,
            "Camera unavailable or busy"
        );
    }

    httpd_resp_set_type(
        request,
        "image/jpeg"
    );

    httpd_resp_set_hdr(
        request,
        "Cache-Control",
        "no-store"
    );

    const esp_err_t error =
        httpd_resp_send(
            request,
            (const char *)frame->buf,
            frame->len
        );

    camera_capture_release(frame);

    return error;
}


/* ==================================================
 * TCP SEND ALL
 * ================================================== */

static esp_err_t send_all(
    httpd_req_t *request,
    const void *buffer,
    size_t remaining
)
{
    const char *data = buffer;

    const int64_t started =
        esp_timer_get_time();

    while (remaining) {

        if (!adas_wifi_connected() ||

            esp_timer_get_time() - started
                > 4000000) {

            return ESP_FAIL;
        }

        const int sent =
            httpd_send(
                request,
                data,
                remaining
            );

        if (sent <= 0) {

            return ESP_FAIL;
        }

        data += sent;

        remaining -= sent;
    }

    return ESP_OK;
}


/* ==================================================
 * GET /stream
 * MJPEG STREAM SERVER
 * ================================================== */

static esp_err_t stream_handler(
    httpd_req_t *request
)
{
    if (!camera_capture_ready()) {

        return unavailable(
            request,
            "Camera initialization failed"
        );
    }

    if (atomic_exchange(
            &s_streaming,
            true
        )) {

        return unavailable(
            request,
            "One upstream stream only"
        );
    }


    /* Allocate PSRAM stream buffer */

    uint8_t *packet =
        heap_caps_malloc(

            PACKET_CAPACITY,

            MALLOC_CAP_SPIRAM |
            MALLOC_CAP_8BIT
        );

    if (!packet) {

        atomic_store(
            &s_streaming,
            false
        );

        return unavailable(
            request,
            "PSRAM stream buffer unavailable"
        );
    }


    /* Disable TCP Nagle algorithm */

    const int no_delay = 1;

    setsockopt(

        httpd_req_to_sockfd(request),

        IPPROTO_TCP,

        TCP_NODELAY,

        &no_delay,

        sizeof(no_delay)
    );


    /* MJPEG HTTP header */

    const char header[] =

        "HTTP/1.0 200 OK\r\n"

        "Content-Type: multipart/x-mixed-replace; "
        "boundary=frame\r\n"

        "Cache-Control: no-store\r\n"

        "Connection: close\r\n\r\n";


    esp_err_t error =
        send_all(
            request,
            header,
            sizeof(header) - 1
        );


    /* Main streaming loop */

    while (error == ESP_OK &&
           adas_wifi_connected()) {

        const int64_t capture_started =
            esp_timer_get_time();

        camera_fb_t *frame =
            camera_capture_get();

        atomic_store(

            &s_capture_us,

            (unsigned)(
                esp_timer_get_time() -
                capture_started
            )
        );

        size_t packet_size = 0;

        if (frame) {

            atomic_store(
                &s_bytes,
                frame->len
            );

            const int part_size =
                snprintf(

                    (char *)packet,

                    128,

                    "--frame\r\n"
                    "Content-Type: image/jpeg\r\n"
                    "Content-Length: %u\r\n\r\n",

                    (unsigned)frame->len
                );


            /* Validate JPEG and buffer size */

            if (

                frame->format == PIXFORMAT_JPEG &&

                part_size > 0 &&

                part_size < 128 &&

                (size_t)part_size +
                    frame->len + 2
                    <= PACKET_CAPACITY

            ) {
                preview_store(frame);

                memcpy(

                    packet + part_size,

                    frame->buf,

                    frame->len
                );

                packet_size =
                    part_size +
                    frame->len + 2;

                memcpy(

                    packet + packet_size - 2,

                    "\r\n",

                    2
                );
            }


            /* Release framebuffer before TCP write */

            camera_capture_release(frame);
        }


        /* Invalid or missing frame */

        if (!packet_size) {

            atomic_fetch_add(
                &s_errors,
                1
            );

            break;
        }


        /* Send complete JPEG packet */

        const int64_t send_started =
            esp_timer_get_time();

        error = send_all(

            request,

            packet,

            packet_size
        );

        atomic_store(

            &s_send_us,

            (unsigned)(
                esp_timer_get_time() -
                send_started
            )
        );

        if (error == ESP_OK) {

            atomic_fetch_add(
                &s_frames,
                1
            );
        }

        vTaskDelay(1);
    }


    /* Release streaming resources */

    heap_caps_free(packet);

    atomic_store(
        &s_streaming,
        false
    );

    return ESP_FAIL;
}


/* ==================================================
 * REGISTER GET ROUTE
 * ================================================== */

static bool register_get(

    httpd_handle_t server,

    const char *path,

    esp_err_t (*handler)(httpd_req_t *)
)
{
    const httpd_uri_t route = {

        .uri = path,

        .method = HTTP_GET,

        .handler = handler,

        .user_ctx = NULL
    };

    return httpd_register_uri_handler(

        server,

        &route

    ) == ESP_OK;
}


/* ==================================================
 * START CAMERA HTTP SERVERS
 * ================================================== */

bool camera_http_start(void)
{
    if (atomic_load(&s_ready)) {

        return true;
    }


    if (!s_preview_lock) {
        s_preview_lock = xSemaphoreCreateMutex();
    }
    if (s_preview_lock && !s_preview) {
        s_preview = heap_caps_malloc(PREVIEW_CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    }

    /* =====================================
     * HTTP CONTROL SERVER - PORT 80
     * ===================================== */

    httpd_config_t config =
        HTTPD_DEFAULT_CONFIG();

    config.stack_size = 8192;

    config.max_uri_handlers = 8;

    config.max_open_sockets = 3;

    config.lru_purge_enable = true;

    config.send_wait_timeout = 2;

    config.recv_wait_timeout = 2;

    esp_err_t error =
        httpd_start(
            &s_control,
            &config
        );

    if (error != ESP_OK) {

        goto fail;
    }


    /* Register existing camera APIs */

    if (

        !register_get(
            s_control,
            "/",
            root_handler
        ) ||

        !register_get(
            s_control,
            "/health",
            health_handler
        ) ||

        !register_get(
            s_control,
            "/capture",
            capture_handler
        )

    ) {

        error = ESP_FAIL;

        goto fail;
    }


    /* Register Wi-Fi status API */

    error =
        wifi_http_register(s_control);

    if (error != ESP_OK) {

        goto fail;
    }


    /* =====================================
     * MJPEG STREAM SERVER - PORT 81
     * ===================================== */

    config.server_port = 81;

    config.ctrl_port++;

    config.max_open_sockets = 2;

    config.lru_purge_enable = false;

    error = httpd_start(

        &s_stream,

        &config
    );

    if (error != ESP_OK) {

        goto fail;
    }

    if (!register_get(

            s_stream,

            "/stream",

            stream_handler

        )) {

        error = ESP_FAIL;

        goto fail;
    }

    atomic_store(
        &s_ready,
        true
    );

    ESP_LOGI(

        TAG,

        "Ready: :80/health, "
        ":80/capture, :81/stream"
    );


    /* =====================================
     * SECURE WIFI SERVER - PORT 443
     * ===================================== */

    error =
        wifi_https_start();

    if (error != ESP_OK) {

        ESP_LOGW(

            TAG,

            "HTTPS unavailable: %s",

            esp_err_to_name(error)
        );

        /*
         * Keep the original camera
         * HTTP and MJPEG services active
         * even when HTTPS fails.
         */

    } else {

        ESP_LOGI(

            TAG,

            "Secure Wi-Fi configuration ready"
        );
    }

    return true;


/* =========================================
 * SERVER START FAILED
 * ========================================= */

fail:

    if (s_stream) {

        httpd_stop(s_stream);
    }

    if (s_control) {

        httpd_stop(s_control);
    }

    s_stream = NULL;

    s_control = NULL;

    atomic_store(
        &s_ready,
        false
    );

    ESP_LOGE(

        TAG,

        "Server start failed: %s",

        esp_err_to_name(error)
    );

    return false;
}


/* ==================================================
 * CAMERA DIAGNOSTIC LOG
 * ================================================== */

void camera_http_log_status(void)
{
    char *text = status_json();

    if (text) {

        ESP_LOGI(

            TAG,

            "CAMERA_DIAG %s",

            text
        );

        cJSON_free(text);
    }
}
