/* Laptop initiates connections; no inbound Windows firewall port required. */
#include "gateway_http.h"
#include "gateway_wifi.h"
#include "gateway_uart.h"
#include "gateway_state.h"
#include "gateway_index_html.h"
#include "gateway_network_config.h"
#include "vars.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "esp_http_server.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "cJSON.h"
#include <stdio.h>
#include <string.h>

static const char *TAG = "GW_HTTP";
static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static gateway_http_status_t state;
static int64_t last_status_us;
static httpd_handle_t server;
static int s_steer_trim = 0;
static bool s_lane_enabled;
static int s_lane_left, s_lane_right;
static uint32_t s_lane_sequence;
static uint32_t s_lane_received_ms;
/* Browser commands can arrive on different HTTP sockets out of order.  Keep
 * only the newest client command so an old drive request can never revive a
 * motor after a newer STOP/release request. */
static int64_t s_last_control_id;

static void load_steer_trim(void) {
    nvs_handle_t h;
    if (nvs_open("adas_cfg", NVS_READONLY, &h) == ESP_OK) {
        int32_t val = 0;
        if (nvs_get_i32(h, "trim", &val) == ESP_OK) {
            if (val >= -30 && val <= 30) {
                s_steer_trim = (int)val;
                ESP_LOGI(TAG, "Loaded steer trim from NVS: %d%%", s_steer_trim);
            }
        }
        nvs_close(h);
    }
}

static void save_steer_trim(int trim) {
    nvs_handle_t h;
    if (nvs_open("adas_cfg", NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_i32(h, "trim", (int32_t)trim);
        nvs_commit(h);
        nvs_close(h);
    }
}

int gateway_get_steer_trim(void) {
    return s_steer_trim;
}

void gateway_lane_command_invalidate(void)
{
    portENTER_CRITICAL(&state_lock);

    s_lane_enabled = false;
    s_lane_left = 0;
    s_lane_right = 0;
    s_lane_received_ms = 0;

    // Co y KHONG reset s_lane_sequence.
    // Sequence cu van phai bi tu choi.

    portEXIT_CRITICAL(&state_lock);
}

bool gateway_lane_command_get(int *left, int *right) {
    bool fresh;
    portENTER_CRITICAL(&state_lock);
    fresh = s_lane_enabled && (uint32_t)(esp_timer_get_time() / 1000ULL - s_lane_received_ms) <= 500U;
    if (fresh) {
        if (left) *left = s_lane_left;
        if (right) *right = s_lane_right;
    }
    portEXIT_CRITICAL(&state_lock);
    return fresh;
}

void gateway_set_steer_trim(int trim) {
    if (trim < -30) trim = -30;
    if (trim > 30) trim = 30;
    if (s_steer_trim != trim) {
        s_steer_trim = trim;
        save_steer_trim(trim);
        ESP_LOGI(TAG, "Steer trim updated and saved: %d%%", trim);
    }
}

static esp_err_t index_handler(httpd_req_t *req) {
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, GATEWAY_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t car_status_handler(httpd_req_t *req) {
    gateway_snapshot_t snap;
    gateway_state_snapshot(&snap);
    char buf[384];
    snprintf(buf, sizeof(buf), "{\"distance_cm\":%d,\"rear_cm\":-1,\"alert\":false,\"trim\":%d,\"ecu_online\":%s,\"radar_clear\":%s,\"radar_no_target_value\":401,\"radar_left_cm\":%d,\"radar_right_cm\":%d,\"radar_center_cm\":%d,\"rx_frames\":%lu,\"invalid_frames\":%lu}",
             snap.distance_valid ? snap.distance_cm : -1, s_steer_trim,
             snap.ecu_online ? "true" : "false", snap.radar_clear ? "true" : "false", snap.dist_fl, snap.dist_fr, snap.dist_fc,
             (unsigned long)snap.rx_frames, (unsigned long)snap.invalid_frames);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    return httpd_resp_sendstr(req, buf);
}

static esp_err_t car_control_handler(httpd_req_t *req) {
    char buf[128] = {0};
    int ret = httpd_req_recv(req, buf, sizeof(buf) - 1);
    if (ret <= 0) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Bad Request");
    }
    buf[ret] = 0;

    cJSON *json = cJSON_Parse(buf);
    if (!json) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    }

    cJSON *j_mode = cJSON_GetObjectItem(json, "mode");
    cJSON *j_spd = cJSON_GetObjectItem(json, "speed");
    cJSON *j_dir = cJSON_GetObjectItem(json, "dir");
    cJSON *j_stop = cJSON_GetObjectItem(json, "stop");
    cJSON *j_trim = cJSON_GetObjectItem(json, "trim");
    cJSON *j_id = cJSON_GetObjectItem(json, "id");

    if (!cJSON_IsNumber(j_id) || j_id->valuedouble <= 0.0) {
        cJSON_Delete(json);
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Missing command id");
    }
    int64_t command_id = (int64_t)j_id->valuedouble;
    bool stale = false;
    portENTER_CRITICAL(&state_lock);
    if (command_id <= s_last_control_id) stale = true;
    else s_last_control_id = command_id;
    portEXIT_CRITICAL(&state_lock);
    if (stale) {
        cJSON_Delete(json);
        httpd_resp_set_type(req, "application/json");
        return httpd_resp_sendstr(req, "{\"ok\":true,\"stale\":true}");
    }

    int mode = j_mode ? j_mode->valueint : 0;
    int speed = j_spd ? j_spd->valueint : 0;
    int dir = j_dir ? j_dir->valueint : 0;
    int stop_flag = j_stop ? j_stop->valueint : 0;
    if (j_trim) {
        gateway_set_steer_trim(j_trim->valueint);
    }
    cJSON_Delete(json);

    int trim = s_steer_trim;
    char cmd[48];
    if (stop_flag == 1) {
        set_var_is_mode_manual(true);
        gateway_uart_send("MODE:MANUAL\n");
        gateway_uart_send("STOP\n");
        ESP_LOGW(TAG, "HTTP -> STOP");
    } else if (mode == 1) {
        set_var_is_mode_manual(false);
        gateway_uart_send("ADAS:ON\nMODE:AUTO\n");
        // Mode 1: Auto Cruise with Trim
        // Phan cung dong co quy uoc xung am (-) la chay TIEN
        int left = -(speed + trim);
        int right = -(speed - trim);
        if (left < -100) { left = -100; }
        if (left > 0) { left = 0; }
        if (right < -100) { right = -100; }
        if (right > 0) { right = 0; }
        snprintf(cmd, sizeof(cmd), "M:%d,%d\n", left, right);
        gateway_uart_send(cmd);
        ESP_LOGI(TAG, "HTTP Auto -> %s", cmd);
    } else {
        set_var_is_mode_manual(true);
        gateway_uart_send("ADAS:OFF\nMODE:MANUAL\n");
        // Mode 0: Manual Drive with Trim
        // Phan cung dong co: xung am (-) la TIEN, xung duong (+) la LUI
        int fwd_left = -(speed + trim);
        int fwd_right = -(speed - trim);
        if (fwd_left < -100) { fwd_left = -100; }
        if (fwd_left > 0) { fwd_left = 0; }
        if (fwd_right < -100) { fwd_right = -100; }
        if (fwd_right > 0) { fwd_right = 0; }

        int rev_left = (speed - trim);
        int rev_right = (speed + trim);
        if (rev_left > 100) { rev_left = 100; }
        if (rev_left < 0) { rev_left = 0; }
        if (rev_right > 100) { rev_right = 100; }
        if (rev_right < 0) { rev_right = 0; }

        int left = 0, right = 0;
        switch (dir) {
            case 1: left = fwd_left; right = fwd_right; break;   // Tien (xung am)
            case 2: left = rev_left; right = rev_right; break;   // Lui (xung duong)
            case 3: left = speed; right = -speed; break;         // Quay Trai: banh trai lui (+), banh phai tien (-)
            case 4: left = -speed; right = speed; break;         // Quay Phai: banh trai tien (-), banh phai lui (+)
            case 0: default: left = 0; right = 0; break;         // Dung
        }
        snprintf(cmd, sizeof(cmd), "M:%d,%d\n", left, right);
        gateway_uart_send(cmd);
        ESP_LOGI(TAG, "HTTP Manual -> %s", cmd);
    }

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    return httpd_resp_sendstr(req, "{\"ok\":true}");
}

static esp_err_t lane_control_handler(httpd_req_t *req)
{
    char token[65];

    // 1. Xac thuc Windows Gateway
    if (httpd_req_get_hdr_value_str(
            req, "X-ADAS-Key",
            token, sizeof(token)) != ESP_OK ||
        strcmp(token, GATEWAY_PAIRING_TOKEN) != 0) {

        return httpd_resp_send_err(
            req, HTTPD_403_FORBIDDEN, "Pairing required");
    }

    // 2. Doc day du HTTP body
    if (req->content_len <= 0 || req->content_len >= 192) {
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST, "Invalid lane command");
    }

    char body[192];
    size_t received = 0;
    const size_t expected = (size_t)req->content_len;

    while (received < expected) {
        int n = httpd_req_recv(
            req, body + received, expected - received);

        if (n <= 0) {
            return httpd_resp_send_err(
                req, HTTPD_400_BAD_REQUEST,
                "Incomplete lane command");
        }

        received += (size_t)n;
    }

    body[received] = '\0';

    // 3. Parse JSON
    cJSON *root = cJSON_Parse(body);

    if (!root) {
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    }

    const cJSON *protocol =
        cJSON_GetObjectItemCaseSensitive(root, "protocol");

    const cJSON *enabled =
        cJSON_GetObjectItemCaseSensitive(root, "enabled");

    const cJSON *sequence =
        cJSON_GetObjectItemCaseSensitive(root, "sequence");

    const cJSON *left =
        cJSON_GetObjectItemCaseSensitive(root, "left");

    const cJSON *right =
        cJSON_GetObjectItemCaseSensitive(root, "right");

    bool valid =
        cJSON_IsNumber(protocol) &&
        protocol->valuedouble == 1.0 &&
        cJSON_IsBool(enabled) &&
        cJSON_IsNumber(sequence) &&
        cJSON_IsNumber(left) &&
        cJSON_IsNumber(right);

    if (!valid) {
        cJSON_Delete(root);
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST,
            "Invalid lane command");
    }

    // 4. Sequence: uint32, nguyen duong, khong tran so
    double seq_value = sequence->valuedouble;

    if (!(seq_value >= 1.0 &&
          seq_value <= 4294967295.0)) {

        cJSON_Delete(root);
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST,
            "Sequence out of range");
    }

    uint32_t seq = (uint32_t)seq_value;

    if ((double)seq != seq_value) {
        cJSON_Delete(root);
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST,
            "Sequence must be integer");
    }

    // 5. PWM phai la so nguyen trong [-50, 0] (hoac 0 khi STOP)
    double lv = left->valuedouble;
    double rv = right->valuedouble;

    if (!(lv >= -50.0 && lv <= 0.0 &&
          rv >= -50.0 && rv <= 0.0)) {

        cJSON_Delete(root);
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST,
            "Lane PWM out of range");
    }

    int l = (int)lv;
    int r = (int)rv;

    if ((double)l != lv || (double)r != rv) {
        cJSON_Delete(root);
        return httpd_resp_send_err(
            req, HTTPD_400_BAD_REQUEST,
            "Lane PWM must be integer");
    }

    bool requested_enabled = cJSON_IsTrue(enabled);

    // STOP / disabled phai luu PWM = 0
    if (!requested_enabled) {
        l = 0;
        r = 0;
    }

    cJSON_Delete(root);

    // 6. Cap nhat trang thai nguyen tu
    bool accepted = false;
    uint32_t stored_seq;
    int stored_left;
    int stored_right;
    bool stored_enabled;

    uint32_t now =
        (uint32_t)(esp_timer_get_time() / 1000ULL);

    portENTER_CRITICAL(&state_lock);

    // Khong cho sequence cu duoc chap nhan lai
    // sau khi watchdog 500ms het han.
    if (seq > s_lane_sequence) {

        s_lane_sequence = seq;
        s_lane_enabled = requested_enabled;

        s_lane_left = l;
        s_lane_right = r;

        s_lane_received_ms = now;
        accepted = true;
    }

    stored_seq = s_lane_sequence;
    stored_left = s_lane_left;
    stored_right = s_lane_right;
    stored_enabled = s_lane_enabled;

    portEXIT_CRITICAL(&state_lock);

    // 7. Tra ve ket qua luu lenh tai CYD
    char response[256];

    snprintf(
        response, sizeof(response),
        "{\"ok\":true,"
        "\"accepted\":%s,"
        "\"sequence\":%lu,"
        "\"stored_sequence\":%lu,"
        "\"stored_enabled\":%s,"
        "\"stored_left\":%d,"
        "\"stored_right\":%d,"
        "\"reason\":\"%s\"}",
        accepted ? "true" : "false",
        (unsigned long)seq,
        (unsigned long)stored_seq,
        stored_enabled ? "true" : "false",
        stored_left,
        stored_right,
        accepted ? "ACCEPTED" : "STALE_SEQUENCE"
    );

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");

    return httpd_resp_sendstr(req, response);
}


static esp_err_t health(httpd_req_t *req) {
    uint8_t mac[6] = {0};
    esp_wifi_get_mac(WIFI_IF_STA, mac);
    gateway_http_status_t status;
    gateway_http_snapshot(&status);
    char json[384];
    snprintf(json, sizeof(json),
        "{\"device\":\"esp32-cyd\",\"firmware\":\"cyd-adas-idf-v1\","
        "\"device_id\":\"%02x:%02x:%02x:%02x:%02x:%02x\",\"uptime_s\":%llu,"
        "\"server_online\":%s,\"camera_known\":%s,\"camera_online\":%s,\"status_updates\":%lu}",
        mac[0],mac[1],mac[2],mac[3],mac[4],mac[5],
        (unsigned long long)(esp_timer_get_time()/1000000ULL),
        status.server_online?"true":"false",status.camera_known?"true":"false",
        status.camera_online?"true":"false",(unsigned long)status.status_ok);
    httpd_resp_set_type(req,"application/json");
    httpd_resp_set_hdr(req,"Cache-Control","no-store");
    return httpd_resp_sendstr(req,json);
}

static esp_err_t server_status(httpd_req_t *req) {
    char token[65];
    if (httpd_req_get_hdr_value_str(req,"X-ADAS-Key",token,sizeof(token)) != ESP_OK ||
        strcmp(token,GATEWAY_PAIRING_TOKEN) != 0)
        return httpd_resp_send_err(req,HTTPD_403_FORBIDDEN,"Pairing required");
    if (req->content_len <= 0 || req->content_len > 256)
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Invalid status");
    char body[257]; size_t received=0;
    while (received < req->content_len) {
        int count=httpd_req_recv(req,body+received,req->content_len-received);
        if (count <= 0) return ESP_FAIL;
        received += count;
    }
    body[received]='\0';
    cJSON *root=cJSON_Parse(body);
    cJSON *protocol=cJSON_GetObjectItemCaseSensitive(root,"protocol");
    cJSON *camera=cJSON_GetObjectItemCaseSensitive(root,"camera_online");
    cJSON *j_fps=cJSON_GetObjectItemCaseSensitive(root,"fps");
    float fps = (j_fps && cJSON_IsNumber(j_fps)) ? (float)j_fps->valuedouble : 0.0f;
    cJSON *j_alert=cJSON_GetObjectItemCaseSensitive(root,"alert_id");
    if (j_alert && cJSON_IsNumber(j_alert)) {
        int aid = (int)j_alert->valuedouble;
        if (aid >= 1 && aid <= 8) {
            gateway_state_set_alert(aid, 2500);
        }
    }
    if (!cJSON_IsNumber(protocol) || protocol->valuedouble != 1 || !cJSON_IsBool(camera)) {
        cJSON_Delete(root);
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Invalid status");
    }
    bool cam=cJSON_IsTrue(camera);
    cJSON_Delete(root);
    portENTER_CRITICAL(&state_lock);
    state.server_online=true; state.camera_known=true; state.camera_online=cam;
    state.camera_fps = fps;
    state.status_http_code=200; state.heartbeat_http_code=200;
    state.status_ok++; state.heartbeat_ok++;
    last_status_us=esp_timer_get_time();
    portEXIT_CRITICAL(&state_lock);
    httpd_resp_set_type(req,"application/json");

    bool ai_req = get_var_adas_fcw() || get_var_adas_ldw();
    char resp_buf[192];
    snprintf(resp_buf, sizeof(resp_buf),
             "{\"ok\":true,\"ai_enabled\":%s,\"aeb\":%s,\"ldw\":%s,\"fcw\":%s,\"lka\":%s,\"manual_mode\":%s}",
             ai_req ? "true" : "false",
             get_var_adas_aeb() ? "true" : "false",
             get_var_adas_ldw() ? "true" : "false",
             get_var_adas_fcw() ? "true" : "false",
             get_var_adas_lka() ? "true" : "false",
             get_var_is_mode_manual() ? "true" : "false");
    return httpd_resp_sendstr(req, resp_buf);
}

static esp_err_t handle_alert_api(httpd_req_t *req) {
    char body[128];
    if (req->content_len <= 0 || req->content_len >= sizeof(body)) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid");
    }
    int received = httpd_req_recv(req, body, req->content_len);
    if (received <= 0) return ESP_FAIL;
    body[received] = '\0';
    cJSON *root = cJSON_Parse(body);
    if (!root) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Bad JSON");
    cJSON *j_id = cJSON_GetObjectItemCaseSensitive(root, "alert_id");
    if (j_id && cJSON_IsNumber(j_id)) {
        int aid = (int)j_id->valuedouble;
        if (aid >= 1 && aid <= 8) {
            gateway_state_set_alert(aid, 3000);
            cJSON_Delete(root);
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req, "{\"ok\":true}");
        }
    }
    cJSON_Delete(root);
    return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid alert_id (1-8)");
}

esp_err_t gateway_http_start(void) {
    if (server) return ESP_OK;
    load_steer_trim();
    httpd_config_t cfg=HTTPD_DEFAULT_CONFIG();
    cfg.stack_size=4096; cfg.max_open_sockets=7; cfg.lru_purge_enable=true;
    cfg.recv_wait_timeout=4; cfg.send_wait_timeout=4;
    esp_err_t err=httpd_start(&server,&cfg);
    if (err != ESP_OK) return err;
    httpd_uri_t get={.uri="/health",.method=HTTP_GET,.handler=health};
    httpd_uri_t post={.uri="/api/server/status",.method=HTTP_POST,.handler=server_status};
    httpd_uri_t alert_uri={.uri="/api/alert",.method=HTTP_POST,.handler=handle_alert_api};
    httpd_uri_t root_page={.uri="/",.method=HTTP_GET,.handler=index_handler};
    httpd_uri_t car_status={.uri="/api/car/status",.method=HTTP_GET,.handler=car_status_handler};
    httpd_uri_t car_ctrl={.uri="/api/car/control",.method=HTTP_POST,.handler=car_control_handler};
    httpd_uri_t lane_ctrl={.uri="/api/server/lane",.method=HTTP_POST,.handler=lane_control_handler};

    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&get));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&post));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&alert_uri));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&root_page));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&car_status));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&car_ctrl));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&lane_ctrl));
    ESP_LOGI(TAG,"CYD Web Dashboard + health service ready on port 80");
    return ESP_OK;

}

void gateway_http_snapshot(gateway_http_status_t *out) {
    if (!out) return;
    portENTER_CRITICAL(&state_lock);
    *out=state;
    bool fresh=last_status_us && esp_timer_get_time()-last_status_us < 6000000;
    portEXIT_CRITICAL(&state_lock);
    if (!fresh || !gateway_wifi_connected()) {
        out->server_online=false; out->camera_known=false; out->camera_online=false;
        out->camera_fps = 0.0f;
        out->status_http_code=0; out->heartbeat_http_code=0;
    }
}
