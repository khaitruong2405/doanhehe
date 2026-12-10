
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include <stdatomic.h>

#include "esp_log.h"
#include "esp_https_server.h"

#include "cJSON.h"

#include "wifi_https.h"
#include "wifi_http.h"
#include "wifi_station.h"
#include "wifi_store.h"

#include "wifi_security_config.h"
#include "camera_capture.h"


#define WIFI_REQUEST_MAX_SIZE 1024

#define WIFI_HTTPS_PORT 443

#define WIFI_HTTPS_CTRL_PORT 32770


static const char *TAG = "wifi_https";

static httpd_handle_t s_https_server = NULL;

static atomic_bool s_https_ready = false;


/* =========================================
 * SECURITY HELPERS
 * ========================================= */

static void secure_clear(void *buffer, size_t size)
{
    volatile unsigned char *p = buffer;

    while (size--) {
        *p++ = 0;
    }
}


/* Constant-time token comparison */

static bool token_equal(
    const char *a,
    const char *b,
    size_t length
)
{
    unsigned char difference = 0;

    for (size_t i = 0; i < length; i++) {

        difference |=
            (unsigned char)a[i] ^
            (unsigned char)b[i];
    }

    return difference == 0;
}


/* Check Authorization header */

static bool authorized(httpd_req_t *request)
{
    char auth[96] = {0};

    static const char expected[] =
        "Bearer " WIFI_API_TOKEN;

    size_t length =
        httpd_req_get_hdr_value_len(
            request,
            "Authorization"
        );

    if (length != sizeof(expected) - 1) {

        return false;
    }

    if (httpd_req_get_hdr_value_str(
            request,
            "Authorization",
            auth,
            sizeof(auth)
        ) != ESP_OK) {

        secure_clear(auth, sizeof(auth));

        return false;
    }

    bool valid = token_equal(
        auth,
        expected,
        sizeof(expected) - 1
    );

    secure_clear(auth, sizeof(auth));

    return valid;
}


/* =========================================
 * JSON RESPONSE
 * ========================================= */

static esp_err_t send_json(
    httpd_req_t *request,
    const char *status,
    const char *body
)
{
    httpd_resp_set_status(
        request,
        status
    );

    httpd_resp_set_type(
        request,
        "application/json"
    );

    httpd_resp_set_hdr(
        request,
        "Cache-Control",
        "no-store"
    );

    return httpd_resp_sendstr(
        request,
        body
    );
}


static esp_err_t unauthorized(
    httpd_req_t *request
)
{
    send_json(
        request,
        "401 Unauthorized",
        "{\"ok\":false,\"error\":\"UNAUTHORIZED\"}"
    );

    return ESP_FAIL;
}


/* =========================================
 * GET /api/wifi/status
 * ========================================= */

static esp_err_t secure_status_handler(
    httpd_req_t *request
)
{
    if (!authorized(request)) {

        return unauthorized(request);
    }

    return wifi_http_status_handler(request);
}


/* =========================================
 * POST /api/wifi/config
 * ========================================= */

static esp_err_t wifi_config_handler(
    httpd_req_t *request
)
{
    if (!authorized(request)) {

        return unauthorized(request);
    }


    /* Validate request size */

    if (request->content_len == 0 ||
        request->content_len >
            WIFI_REQUEST_MAX_SIZE) {

        send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"INVALID_SIZE\"}"
        );

        return ESP_FAIL;
    }


    /* Receive complete request body */

    char body[WIFI_REQUEST_MAX_SIZE + 1] = {0};

    size_t received = 0;

    while (received < request->content_len) {

        int result = httpd_req_recv(
            request,
            body + received,
            request->content_len - received
        );

        if (result <= 0) {

            secure_clear(body, sizeof(body));

            send_json(
                request,
                "400 Bad Request",
                "{\"ok\":false,\"error\":\"RECEIVE_FAILED\"}"
            );

            return ESP_FAIL;
        }

        received += result;
    }

    body[received] = '\0';


    /* Reject embedded null bytes */

    if (memchr(body, '\0', received) ||
        strstr(body, "\\u0000")) {

        secure_clear(body, sizeof(body));

        return send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"INVALID_JSON\"}"
        );
    }


    /* Parse JSON */

    cJSON *json = cJSON_ParseWithLengthOpts(
        body,
        received + 1,
        NULL,
        true
    );

    secure_clear(body, sizeof(body));

    if (!json || !cJSON_IsObject(json)) {

        cJSON_Delete(json);

        return send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"INVALID_JSON\"}"
        );
    }


    /* Extract credentials */

    cJSON *ssid = cJSON_GetObjectItemCaseSensitive(
        json,
        "ssid"
    );

    cJSON *password =
        cJSON_GetObjectItemCaseSensitive(
            json,
            "password"
        );

    if (!cJSON_IsString(ssid) ||
        !cJSON_IsString(password)) {

        cJSON_Delete(json);

        return send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"MISSING_FIELDS\"}"
        );
    }

    size_t ssid_len =
        strlen(ssid->valuestring);

    size_t password_len =
        strlen(password->valuestring);


    /* Validate credential lengths */

    if (ssid_len < 1 || ssid_len > 32 ||
        password_len < 8 || password_len > 63) {

        secure_clear(
            password->valuestring,
            password_len
        );

        cJSON_Delete(json);

        return send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"INVALID_CREDENTIALS\"}"
        );
    }


    /* Create runtime Wi-Fi configuration */

    wifi_credentials_t credentials = {0};

    memcpy(
        credentials.ssid,
        ssid->valuestring,
        ssid_len
    );

    memcpy(
        credentials.password,
        password->valuestring,
        password_len
    );

    secure_clear(
        password->valuestring,
        password_len
    );

    cJSON_Delete(json);


    /* Request Wi-Fi trial */

    esp_err_t err =
        adas_wifi_trial_request(&credentials);

    secure_clear(
        &credentials,
        sizeof(credentials)
    );

    if (err == ESP_ERR_INVALID_ARG) {

        return send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"INVALID_CREDENTIALS\"}"
        );
    }

    if (err == ESP_ERR_INVALID_STATE) {

        return send_json(
            request,
            "409 Conflict",
            "{\"ok\":false,\"error\":\"WIFI_NOT_READY_OR_BUSY\"}"
        );
    }

    if (err != ESP_OK) {

        return send_json(
            request,
            "500 Internal Server Error",
            "{\"ok\":false,\"error\":\"TRIAL_FAILED\"}"
        );
    }


    /* Return response before changing Wi-Fi */

    ESP_LOGI(TAG, "New Wi-Fi trial accepted");

    return send_json(
        request,
        "202 Accepted",
        "{"
        "\"ok\":true,"
        "\"state\":\"PENDING\","
        "\"apply_delay_ms\":2000,"
        "\"connect_timeout_ms\":30000,"
        "\"confirm_timeout_ms\":90000"
        "}"
    );
}


/* =========================================
 * POST /api/wifi/confirm
 * ========================================= */

static esp_err_t wifi_confirm_handler(
    httpd_req_t *request
)
{
    if (!authorized(request)) {

        return unauthorized(request);
    }

    if (request->content_len != 0) {

        send_json(
            request,
            "400 Bad Request",
            "{\"ok\":false,\"error\":\"BODY_NOT_ALLOWED\"}"
        );

        return ESP_FAIL;
    }

    esp_err_t err =
        adas_wifi_trial_confirm();

    if (err == ESP_ERR_INVALID_STATE) {

        return send_json(
            request,
            "409 Conflict",
            "{\"ok\":false,\"error\":\"NOT_WAITING_CONFIRM\"}"
        );
    }

    if (err != ESP_OK) {

        return send_json(
            request,
            "500 Internal Server Error",
            "{\"ok\":false,\"error\":\"NVS_SAVE_FAILED\"}"
        );
    }

    ESP_LOGI(TAG, "Wi-Fi configuration confirmed");

    return send_json(
        request,
        "200 OK",
        "{"
        "\"ok\":true,"
        "\"state\":\"IDLE\","
        "\"saved\":true"
        "}"
    );
}


/* =========================================
 * REGISTER HTTPS ROUTES
 * ========================================= */

static esp_err_t camera_profile_handler(httpd_req_t *request)
{
    if (!authorized(request)) return unauthorized(request);
    if (request->method == HTTP_POST) {
        char body[64];
        if (request->content_len <= 0 || request->content_len >= sizeof(body))
            return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Expected profile LDW, FCW or LKA");
        size_t received = 0;
        while (received < request->content_len) {
            int n = httpd_req_recv(request, body + received, request->content_len - received);
            if (n <= 0) return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Incomplete profile request");
            received += n;
        }
        body[received] = 0;
        cJSON *json = cJSON_Parse(body);
        cJSON *profile = cJSON_GetObjectItemCaseSensitive(json, "profile");
        bool valid = cJSON_IsString(profile) &&
            (!strcmp(profile->valuestring, "FCW") || !strcmp(profile->valuestring, "LDW") || !strcmp(profile->valuestring, "LKA"));
        bool vga = valid && !strcmp(profile->valuestring, "FCW");
        cJSON_Delete(json);
        if (!valid) return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Unknown camera profile");
        esp_err_t err = camera_capture_profile(vga);
        if (err != ESP_OK) {
            char error[128];
            snprintf(error, sizeof(error), "Camera profile failed: %s; camera data invalid", esp_err_to_name(err));
            httpd_resp_set_status(request, "503 Service Unavailable");
            return httpd_resp_sendstr(request, error);
        }
    }
    unsigned w=0,h=0,q=0,g=0;
    if (!camera_capture_status(&w,&h,&q,&g) || !camera_capture_ready()) {
        httpd_resp_set_status(request, "503 Service Unavailable");
        return httpd_resp_sendstr(request, "Camera data invalid");
    }
    char body[160];
    snprintf(body,sizeof(body), "{\"width\":%u,\"height\":%u,\"quality\":%u,\"generation\":%u,\"camera_ready\":true}",w,h,q,g);
    httpd_resp_set_type(request,"application/json");
    httpd_resp_set_hdr(request,"Cache-Control","no-store");
    return httpd_resp_sendstr(request,body);
}

static esp_err_t register_route(
    const char *path,
    httpd_method_t method,
    esp_err_t (*handler)(httpd_req_t *)
)
{
    const httpd_uri_t route = {

        .uri = path,

        .method = method,

        .handler = handler,

        .user_ctx = NULL
    };

    return httpd_register_uri_handler(
        s_https_server,
        &route
    );
}


/* =========================================
 * START HTTPS SERVER
 * ========================================= */

esp_err_t wifi_https_start(void)
{
    if (atomic_load(&s_https_ready)) {

        return ESP_OK;
    }

    httpd_ssl_config_t config =
        HTTPD_SSL_CONFIG_DEFAULT();


    /* TLS configuration */

    config.servercert = WIFI_TLS_CERT;

    config.servercert_len =
        sizeof(WIFI_TLS_CERT);

    config.prvtkey_pem = WIFI_TLS_KEY;

    config.prvtkey_len =
        sizeof(WIFI_TLS_KEY);

    config.port_secure = WIFI_HTTPS_PORT;

    config.transport_mode =
        HTTPD_SSL_TRANSPORT_SECURE;


    /* HTTP server configuration */

    config.httpd.ctrl_port =
        WIFI_HTTPS_CTRL_PORT;

    config.httpd.stack_size = 12288;

    config.httpd.max_open_sockets = 1;

    config.httpd.max_uri_handlers = 6;

    config.httpd.lru_purge_enable = true;

    config.httpd.recv_wait_timeout = 3;

    config.httpd.send_wait_timeout = 3;


    /* Start secure server */

    esp_err_t err = httpd_ssl_start(
        &s_https_server,
        &config
    );

    if (err != ESP_OK) {

        s_https_server = NULL;

        ESP_LOGE(
            TAG,
            "HTTPS start failed: %s",
            esp_err_to_name(err)
        );

        return err;
    }


    /* Register secure API */

    err = register_route(
        "/api/wifi/status",
        HTTP_GET,
        secure_status_handler
    );

    if (err != ESP_OK)
        goto fail;

    err = register_route(
        "/api/wifi/config",
        HTTP_POST,
        wifi_config_handler
    );

    if (err != ESP_OK)
        goto fail;

    err = register_route(
        "/api/wifi/confirm",
        HTTP_POST,
        wifi_confirm_handler
    );

    if (err != ESP_OK)
        goto fail;


    err = register_route("/api/camera/profile", HTTP_GET, camera_profile_handler);
    if (err != ESP_OK) goto fail;
    err = register_route("/api/camera/profile", HTTP_POST, camera_profile_handler);
    if (err != ESP_OK) goto fail;

    atomic_store(&s_https_ready, true);

    ESP_LOGI(
        TAG,
        "Secure Wi-Fi API ready on port 443"
    );

    return ESP_OK;


fail:

    httpd_ssl_stop(s_https_server);

    s_https_server = NULL;

    atomic_store(&s_https_ready, false);

    ESP_LOGE(
        TAG,
        "HTTPS route registration failed: %s",
        esp_err_to_name(err)
    );

    return err;
}


/* =========================================
 * HTTPS STATUS
 * ========================================= */

bool wifi_https_ready(void)
{
    return atomic_load(&s_https_ready);
}

