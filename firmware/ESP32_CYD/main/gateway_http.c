/* Laptop initiates connections; no inbound Windows firewall port required. */
#include "gateway_http.h"
#include "gateway_user_intent.h"
#include "gateway_wifi.h"
#include "gateway_uart.h"
#include "gateway_state.h"
#include "gateway_index_html.h"
#include "gateway_web.h"
#include "gateway_network_config.h"
#include "vars.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "esp_http_server.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "cJSON.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

bool gateway_web_lka_generation(uint32_t generation);

static const char *TAG = "GW_HTTP";
static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static gateway_http_status_t state;
static int64_t last_status_us;
static httpd_handle_t server;
static int s_steer_trim = 0;
/* Assist is a steering-only lease; never grants motion authority. */
static int s_assist_trim = 0;
static uint32_t s_assist_trim_ms = 0;
static uint32_t s_assist_generation = 0;
static bool s_assist_enabled = false;
static bool s_assist_valid = false;
static bool s_assist_forward_active = false;
static bool s_assist_blocked = false;

/* Match the existing MANUAL forward mixer: negative means forward.
 * Positive trim follows the existing positive steer convention.
 * Speed remains the user-selected PWM ceiling; never boost either wheel. */
static void assist_mix_forward(int speed, int trim, int *left, int *right) {
    if (trim > speed) trim = speed;
    if (trim < -speed) trim = -speed;
    *left = -speed;
    *right = -speed;
    if (trim > 0) *left += trim;
    else if (trim < 0) *right -= trim;
}
static bool s_lane_enabled;
static int s_lane_left, s_lane_right;
static uint32_t s_lane_sequence;
static uint32_t s_lane_received_ms;
/* Manual control independent watchdog variables */
static bool s_manual_driving = false;
/* HOLD is a user-started forward lease; a KEEP never starts a stopped session. */
static int64_t s_manual_hold_session = 0;
static uint32_t s_manual_cmd_received_ms = 0;
/* Browser commands can arrive on different HTTP sockets out of order.  Keep
 * only the newest client command so an old drive request can never revive a
 * motor after a newer STOP/release request. */
static int64_t s_last_control_id;
static bool s_mode_manual = true;
static uint32_t s_auto_epoch;
static uint32_t s_auto_entered_ms;
static bool s_auto_has_command;
/* Continuous forward AUTO has no lane authority. Browser lease is tied to the START ID. Legacy AEBTEST wire names retained. */
static int64_t s_test_session;
static uint32_t s_test_start_ms, s_test_keep_ms, s_test_tx_ms;
static bool s_test_seen_active;
/* User intent is diagnostic, never an actuator permission. */
static bool s_user_requested_auto = false;
static const char *s_auto_stop_reason = "NONE";

void gateway_note_user_mode(bool auto_requested) {
    portENTER_CRITICAL(&state_lock);
    s_user_requested_auto = auto_requested;
    s_auto_stop_reason = "NONE";
    portEXIT_CRITICAL(&state_lock);
}

void gateway_note_auto_fault(gateway_auto_fault_t fault) {
    portENTER_CRITICAL(&state_lock);
    if (!s_mode_manual && s_user_requested_auto) {
        s_auto_stop_reason = fault == GW_AUTO_FAULT_AEB ? "AEB_STOP" : "AUTO_WATCHDOG";
    }
    portEXIT_CRITICAL(&state_lock);
}


volatile float g_steering_requested = 0.0f;
volatile float g_steering_effective = 0.0f;
volatile float g_throttle_cmd = 0.0f;
volatile float g_human_cmd = 0.0f;
extern volatile int g_last_manual_left;
extern volatile int g_last_manual_right;
extern volatile uint32_t g_last_cmd_id;
extern volatile uint32_t g_last_cmd_ts_ms;
extern volatile bool g_last_cmd_valid;
static char s_control_source[24] = "CYD_JOYSTICK";
static char s_control_mode[16] = "MANUAL";

/* Called on both touchscreen and phone mode changes. No wheel command here. */
void gateway_drive_mode_changed(bool manual) {
    portENTER_CRITICAL(&state_lock);
    if (manual != s_mode_manual) {
        s_mode_manual = manual;
        if (manual) s_user_requested_auto=false;
        if (!manual) { ++s_auto_epoch; s_auto_entered_ms=(uint32_t)(esp_timer_get_time()/1000ULL); }
        s_test_session=0; s_test_seen_active=false;
        s_lane_enabled=false; s_lane_left=0; s_lane_right=0;
        s_lane_received_ms=0; s_manual_driving=false; s_manual_hold_session=0; s_auto_has_command=false;
        s_assist_forward_active=false; s_assist_blocked=false;
        g_last_cmd_valid=true;
        g_last_manual_left=0;g_last_manual_right=0;
        g_steering_requested=0;g_steering_effective=0;g_throttle_cmd=0;g_human_cmd=0;
        strncpy(s_control_source,manual?"CYD_STOP":"AUTO_REQUEST",sizeof(s_control_source)-1);
        strncpy(s_control_mode,manual?"MANUAL":"AUTO",sizeof(s_control_mode)-1);
        /* This intent counter is independent of UART telemetry command IDs. */
    }
    portEXIT_CRITICAL(&state_lock);
}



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

void gateway_manual_watchdog_check(void) {
    bool trigger_stop = false;
    gateway_snapshot_t assist_snapshot;
    gateway_state_snapshot(&assist_snapshot);

    portENTER_CRITICAL(&state_lock);
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000ULL);
    bool assist_expired = s_assist_forward_active &&
        (s_assist_blocked || !s_assist_enabled || !s_assist_valid ||
         !assist_snapshot.ecu_online || !gateway_web_lka_generation(s_assist_generation) ||
         (uint32_t)(now - s_assist_trim_ms) > 500U);
    bool hold_fault = s_manual_hold_session != 0 &&
        (!assist_snapshot.ecu_online || (assist_snapshot.brake_valid && assist_snapshot.brake_active));
    if (s_manual_driving && (assist_expired || hold_fault || (uint32_t)(now - s_manual_cmd_received_ms) > 500U)) {
        s_manual_hold_session = 0;
        s_manual_driving = false;
        if (s_assist_forward_active) s_assist_blocked = true;
        s_assist_forward_active = false;
        g_steering_requested = 0.0f;
        g_steering_effective = 0.0f;
        g_throttle_cmd = 0.0f;
        g_human_cmd = 0.0f;
        g_last_manual_left = 0;
        g_last_manual_right = 0;
        strncpy(s_control_source, assist_expired ? "ASSIST_STOP" : hold_fault ? "HOLD_FAULT_STOP" : "MANUAL_WATCHDOG_STOP", sizeof(s_control_source) - 1);
        trigger_stop = true;
    }
    portEXIT_CRITICAL(&state_lock);

    if (trigger_stop) {
        gateway_uart_send("MODE:MANUAL\nSTOP\n");
        ESP_LOGW(TAG, "Manual/assist watchdog: Safe STOP sent to motors!");
    }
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
    return httpd_resp_send(req, GATEWAY_INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t status_handler(httpd_req_t *req) {
    gateway_snapshot_t snap;
    gateway_state_snapshot(&snap);
    enum { status_capacity = 3584 };
    static char buf[status_capacity];
    portENTER_CRITICAL(&state_lock);
    float st_req = g_steering_requested;
    float st_eff = g_steering_effective;
    float th_cmd = g_throttle_cmd;
    float h_cmd = g_human_cmd;
    int ml = g_last_manual_left;
    int mr = g_last_manual_right;
    uint32_t cid = g_last_cmd_id;
    uint32_t cts = g_last_cmd_ts_ms;
    bool cvalid = g_last_cmd_valid;
    char csrc[24];
    strncpy(csrc, s_control_source, sizeof(csrc) - 1);
    csrc[sizeof(csrc) - 1] = 0;
    char cmode[16];
    strncpy(cmode, s_control_mode, sizeof(cmode) - 1);
    cmode[sizeof(cmode) - 1] = 0;
    const bool requested_auto = s_user_requested_auto;
    const bool effective_manual = s_mode_manual;
    const bool lane_fresh = !effective_manual && s_test_session != 0 && s_test_seen_active &&
        (uint32_t)(esp_timer_get_time()/1000ULL - s_test_keep_ms) <= 500U;
    const char *auto_stop_reason = s_auto_stop_reason;
    portEXIT_CRITICAL(&state_lock);

    /* Diagnostic fields only; age is local RX age, not sensor age. */
    char ttc_json[320];
    uint32_t ttc_now=(uint32_t)(esp_timer_get_time()/1000ULL);
    int used=0;
    ttc_json[used++]='[';
    for (int i=0;i<3;++i) {
        gateway_ttc_sample_t t=snap.ttc[i];
        bool fresh=t.received_ms && ttc_now-t.received_ms<=350U;
        int n=snprintf(ttc_json+used,sizeof(ttc_json)-(size_t)used,
            "%s[%lu,%ld,%lld,%lld,%lu]",
            i?",":"",(unsigned long)(fresh?t.distance_cm:999U),
            (long)(fresh?t.closing_mm_s:0),
            fresh&&t.relative_ms!=UINT32_MAX?(long long)t.relative_ms:-1LL,
            fresh&&t.stationary_ms!=UINT32_MAX?(long long)t.stationary_ms:-1LL,
            (unsigned long)(fresh?t.sample_ms:0U));
        if(n<0 || (size_t)n>=sizeof(ttc_json)-(size_t)used-2U) { used=1; break; }
        used+=n;
    }
    ttc_json[used++]=']';ttc_json[used]=0;
    /* Diagnostic arrays are null until received, or when RX stale.
       Fault generations can arrive on different frames; compare seq across rows. */
    static char radar_diag_json[1024];
    size_t du=0;
    radar_diag_json[du++]='[';
    for (unsigned k=0;k<2U;++k) {
        if(k) radar_diag_json[du++]=',';
        radar_diag_json[du++]='[';
        for(unsigned i=0;i<3U;++i) {
            if(i) radar_diag_json[du++]=',';
            if(!snap.ecu_online || !snap.radar_diag_rx[k][i] ||
               ttc_now-snap.radar_diag_rx[k][i]>1500U) {
                memcpy(radar_diag_json+du,"null",4);du+=4;continue;
            }
            radar_diag_json[du++]='[';
            for(unsigned j=0;j<13U;++j) {
                int n=snprintf(radar_diag_json+du,sizeof(radar_diag_json)-du,"%s%lu",
                    j?",":"",(unsigned long)snap.radar_diag[k][i][j]);
                if(n<0 || (size_t)n>=sizeof(radar_diag_json)-du-8U)
                    return httpd_resp_send_err(req,HTTPD_500_INTERNAL_SERVER_ERROR,"Radar diagnostic overflow");
                du+=(size_t)n;
            }
            radar_diag_json[du++]=']';
        }
        radar_diag_json[du++]=']';
    }
    radar_diag_json[du++]=']';radar_diag_json[du]=0;
    char web_metadata[256];
    gateway_web_metadata(web_metadata, sizeof(web_metadata));
    char adas_meta[384],speaker_meta[256];
    uint32_t radar_age = snap.fcw_radar_rx_ms ? ttc_now - snap.fcw_radar_rx_ms : UINT32_MAX;
    bool fcw_radar_fresh = snap.ecu_online && radar_age <= 350U;
    gateway_web_telemetry_json(adas_meta,sizeof(adas_meta),speaker_meta,sizeof(speaker_meta));
    int length = snprintf(buf, status_capacity,
             "{\"ok\":true,\"steering_requested\":%.3f,\"steering_effective\":%.3f,\"throttle_cmd\":%.3f,"
             "\"human_cmd\":%.3f,\"manual_left\":%d,\"manual_right\":%d,\"command_id\":%lu,\"command_ts_ms\":%lu,"
             "\"control_source\":\"%s\",\"control_mode\":\"%s\",\"command_valid\":%s,\"firmware_version\":\"cyd-adas-v3.0-auto-web\",\"auto_epoch\":%lu,"
             "\"distance_cm\":%d,\"rear_cm\":-1,\"alert\":false,\"trim\":%d,\"ecu_online\":%s,\"radar_clear\":%s,"
             "\"radar_no_target_value\":401,\"radar_left_cm\":%d,\"radar_right_cm\":%d,\"radar_center_cm\":%d,"
             "\"fcw_radar_fresh\":%s,\"fcw_radar_age_ms\":%lu,\"fcw_radar_cm\":%d,\"fcw_radar_complete\":%s,"
             "\"rx_frames\":%lu,\"invalid_frames\":%lu,"
             "\"requested_mode\":\"%s\",\"motion_state\":\"%s\",\"auto_stop_reason\":\"%s\",\"aeb_test_state\":%u,\"aeb_test_detail\":%u,\"aeb_test_pwm\":%u,\"aeb_test_valid\":%s,\"aeb_ttc_actuation\":%s,\"applied_left\":%d,\"applied_right\":%d,\"applied_age_ms\":%lu,\"command_age_ms\":%lu,\"ttc\":%s,\"radar_diag\":%s,\"web\":%s,\"adas\":%s,\"speaker\":%s}",
             st_req, st_eff, th_cmd, h_cmd, ml, mr,
             (unsigned long)cid, (unsigned long)cts,
             csrc, cmode, cvalid ? "true" : "false", (unsigned long)s_auto_epoch,
             snap.distance_valid ? snap.distance_cm : -1, s_steer_trim,
             snap.ecu_online ? "true" : "false", snap.radar_clear ? "true" : "false",
             snap.dist_fl, snap.dist_fr, snap.dist_fc,
             fcw_radar_fresh ? "true" : "false", (unsigned long)radar_age,
             fcw_radar_fresh ? snap.fcw_radar_cm : 999,
             fcw_radar_fresh && snap.fcw_radar_complete ? "true" : "false",
             (unsigned long)snap.rx_frames, (unsigned long)snap.invalid_frames,
             !effective_manual && requested_auto ? "AUTO" : "MANUAL",
             !effective_manual && requested_auto ? (lane_fresh ? "AUTO_COMMAND_FRESH" : "AUTO_WAIT_GUIDANCE") : "MANUAL",
             auto_stop_reason, (unsigned)snap.aeb_test_state, (unsigned)snap.aeb_test_detail,
             (unsigned)snap.aeb_test_pwm, snap.ecu_online && snap.aeb_test_ms && ttc_now-snap.aeb_test_ms<=350U?"true":"false",
             snap.aeb_ttc_actuation?"true":"false", snap.applied_left, snap.applied_right,
             (unsigned long)(snap.aeb_test_ms ? ttc_now-snap.aeb_test_ms : UINT32_MAX),
             (unsigned long)(cvalid ? ttc_now-cts : UINT32_MAX),
             ttc_json, radar_diag_json, web_metadata, adas_meta, speaker_meta);
    if (length < 0 || length >= status_capacity) {
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Status overflow");
    }

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    esp_err_t res = httpd_resp_sendstr(req, buf);
    return res;
}

static esp_err_t car_status_handler(httpd_req_t *req) {
    return status_handler(req);
}

/* Shared lease validation: neither HTTP nor WS can start or re-arm AUTO here. */
static bool auto_lease_refresh(double session) {
    bool accepted=false;
    portENTER_CRITICAL(&state_lock);
    uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
    if (s_test_session!=0 && !s_mode_manual &&
        session==(double)s_test_session &&
        now-s_test_keep_ms<=500U) {
        s_test_keep_ms=now;
        accepted=true;
    }
    portEXIT_CRITICAL(&state_lock);
    return accepted;
}

static esp_err_t car_control_handler(httpd_req_t *req) {
    char buf[256] = {0};
    if (req->content_len<=0 || req->content_len>=sizeof(buf))
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Invalid command length");
    size_t received=0;
    while (received<(size_t)req->content_len) {
        int ret=httpd_req_recv(req,buf+received,(size_t)req->content_len-received);
        if (ret<=0) return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Incomplete command");
        received+=(size_t)ret;
    }
    buf[received]=0;

    cJSON *json = cJSON_Parse(buf);
    if (!json) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    }

    cJSON *j_keep = cJSON_GetObjectItem(json, "aeb_keep");
    cJSON *stop_first = cJSON_GetObjectItem(json, "stop");
    /* STOP wins even if a malformed client includes a keep field. */
    if (j_keep && !(cJSON_IsNumber(stop_first) && stop_first->valueint==1)) {
        bool accepted = cJSON_IsNumber(j_keep) && auto_lease_refresh(j_keep->valuedouble);
        cJSON_Delete(json);
        httpd_resp_set_type(req,"application/json");
        return httpd_resp_sendstr(req, accepted ? "{\"ok\":true}" : "{\"ok\":false}");
    }
    cJSON *j_mode = cJSON_GetObjectItem(json, "mode");
    cJSON *j_spd = cJSON_GetObjectItem(json, "speed");
    cJSON *j_dir = cJSON_GetObjectItem(json, "dir");
    cJSON *j_stop = cJSON_GetObjectItem(json, "stop");
    cJSON *j_trim = cJSON_GetObjectItem(json, "trim");
    cJSON *j_steer = cJSON_GetObjectItem(json, "steer");
    cJSON *j_id = cJSON_GetObjectItem(json, "id");
    cJSON *j_hold_start = cJSON_GetObjectItemCaseSensitive(json, "hold_start");
    cJSON *j_hold_keep = cJSON_GetObjectItemCaseSensitive(json, "hold_keep");
    bool hold_start = cJSON_IsTrue(j_hold_start);
    bool hold_keep = j_hold_keep != NULL;
    double hold_token = cJSON_IsNumber(j_hold_keep) ? j_hold_keep->valuedouble : 0.0;

    bool explicit_stop=cJSON_IsNumber(j_stop) && j_stop->valueint==1;
    bool valid_id=cJSON_IsNumber(j_id) && isfinite(j_id->valuedouble) &&
                  j_id->valuedouble>=1.0 && j_id->valuedouble<=9007199254740991.0 &&
                  floor(j_id->valuedouble)==j_id->valuedouble;
    if (!explicit_stop && !valid_id) {
        cJSON_Delete(json);
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Missing command id");
    }
    int64_t command_id=valid_id?(int64_t)j_id->valuedouble:0;
    bool stale=false;
    portENTER_CRITICAL(&state_lock);
    if (!explicit_stop && command_id<=s_last_control_id) stale=true;
    if (command_id>s_last_control_id) s_last_control_id=command_id;
    portEXIT_CRITICAL(&state_lock);
    if (stale) {
        cJSON_Delete(json);httpd_resp_set_type(req,"application/json");
        return httpd_resp_sendstr(req,"{\"ok\":true,\"stale\":true}");
    }
    if (!explicit_stop && (!cJSON_IsNumber(j_mode) ||
        (j_mode->valuedouble!=0.0 && j_mode->valuedouble!=1.0) ||
        !cJSON_IsNumber(j_spd) || !isfinite(j_spd->valuedouble) ||
        j_spd->valuedouble<0.0 || j_spd->valuedouble>100.0 ||
        floor(j_spd->valuedouble)!=j_spd->valuedouble)) {
        cJSON_Delete(json);
        return httpd_resp_send_err(req,HTTPD_400_BAD_REQUEST,"Invalid mode or PWM");
    }
    int mode=j_mode?j_mode->valueint:0;
    int speed=j_spd?j_spd->valueint:0;
    int dir=j_dir?j_dir->valueint:0;
    int stop_flag=explicit_stop?1:0;
    if (j_trim) {
        gateway_set_steer_trim(j_trim->valueint);
    }

    float steer_req = 0.0f;
    if (j_steer && cJSON_IsNumber(j_steer)) {
        steer_req = (float)j_steer->valuedouble;
    } else if (dir == 3) {
        steer_req = -1.0f;
    } else if (dir == 4) {
        steer_req = 1.0f;
    }

    cJSON_Delete(json);

    if (!explicit_stop && (hold_start || hold_keep)) {
        if ((hold_start && hold_keep) || mode != 0 || dir != 1 || speed <= 0 ||
            fabsf(steer_req) >= 0.01f) {
            return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid HOLD command");
        }
        gateway_snapshot_t hold_snapshot;
        gateway_state_snapshot(&hold_snapshot);
        uint32_t hold_now = (uint32_t)(esp_timer_get_time()/1000ULL);
        portENTER_CRITICAL(&state_lock);
        bool safe = s_mode_manual && hold_snapshot.ecu_online &&
            !(hold_snapshot.brake_valid && hold_snapshot.brake_active);
        bool allowed = safe && (hold_start ?
            (!s_manual_driving && !s_manual_hold_session && !s_assist_blocked) :
            (s_manual_hold_session != 0 && hold_token == (double)s_manual_hold_session &&
             s_manual_driving && hold_now - s_manual_cmd_received_ms <= 500U &&
             !s_assist_blocked &&
             (!s_assist_forward_active || (s_assist_enabled && s_assist_valid &&
                 hold_now - s_assist_trim_ms <= 500U &&
                 gateway_web_lka_generation(s_assist_generation)))));
        const char *hold_reason = !s_mode_manual ? "HOLD_NOT_MANUAL" :
            !hold_snapshot.ecu_online ? "HOLD_ECU_OFFLINE" :
            (hold_snapshot.brake_valid && hold_snapshot.brake_active) ? "HOLD_BRAKE_ACTIVE" :
            s_assist_blocked ? "HOLD_LKA_BLOCKED_PRESS_STOP" :
            hold_start ? "HOLD_ALREADY_DRIVING_PRESS_STOP" :
            (!s_manual_hold_session || hold_token != (double)s_manual_hold_session) ? "HOLD_SESSION_ENDED" :
            !s_manual_driving || hold_now-s_manual_cmd_received_ms>500U ? "HOLD_EXPIRED" :
            "HOLD_LKA_STALE";
        portEXIT_CRITICAL(&state_lock);
        if (!allowed) {
            char response[112];
            snprintf(response,sizeof(response),"{\"ok\":false,\"reason\":\"%s\"}",hold_reason);
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req,response);
        }
    }

    if (steer_req < -1.0f) steer_req = -1.0f;
    if (steer_req > 1.0f) steer_req = 1.0f;
    if (speed < 0) speed = 0;
    if (speed > 100) speed = 100;

    char cmd[48];
    /* An active AUTO session accepts only STOP or its own lease refresh. */
    portENTER_CRITICAL(&state_lock);
    bool test_busy=s_test_session != 0;
    portEXIT_CRITICAL(&state_lock);
    if (test_busy && !explicit_stop) {
        httpd_resp_set_type(req,"application/json");
        return httpd_resp_sendstr(req,"{\"ok\":false,\"reason\":\"AEB_TEST_BUSY\"}");
    }
    gateway_note_user_mode(mode == 1 && stop_flag != 1);
    if (stop_flag == 1 || (mode != 1 && (speed == 0 || (dir == 0 && fabsf(steer_req) < 0.01f)))) {
        gateway_lane_command_invalidate();
        set_var_is_mode_manual(true);
        gateway_uart_send("MODE:MANUAL\nSTOP\n");
        portENTER_CRITICAL(&state_lock);
        s_manual_driving = false;
        s_manual_hold_session = 0;
        s_assist_forward_active = false;
        s_assist_blocked = false;
        g_steering_requested = 0.0f;
        g_steering_effective = 0.0f;
        g_throttle_cmd = 0.0f;
        g_human_cmd = 0.0f;
        g_last_manual_left = 0;
        g_last_manual_right = 0;
        g_last_cmd_id = (uint32_t)command_id;
        g_last_cmd_ts_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_last_cmd_valid = true;
        strncpy(s_control_source, (stop_flag == 1) ? "CYD_STOP" : "CYD_JOYSTICK", sizeof(s_control_source) - 1);
        strncpy(s_control_mode, "MANUAL", sizeof(s_control_mode) - 1);
        portEXIT_CRITICAL(&state_lock);
        ESP_LOGI(TAG, "HTTP -> STOP / ZERO_SPEED");
    } else if (mode == 1) {
        gateway_snapshot_t snap; gateway_state_snapshot(&snap);
        uint32_t now = (uint32_t)(esp_timer_get_time()/1000ULL);
        bool sensors_ok = snap.dist_fl >= 2 && snap.dist_fl <= 401 &&
                          snap.dist_fr >= 2 && snap.dist_fr <= 401 &&
                          snap.dist_fc >= 2 && snap.dist_fc <= 401;
        if (speed < 20 || speed > 50 || !snap.ecu_online || !sensors_ok ||
            !snap.aeb_test_ms || now - snap.aeb_test_ms > 350U ||
            !gateway_web_aeb_confirmed()) {
            set_var_is_mode_manual(true);
            gateway_uart_send("STOP\nMODE:MANUAL\n");
            httpd_resp_set_type(req,"application/json");
            return httpd_resp_sendstr(req,"{\"ok\":false,\"reason\":\"AEB_TEST_NOT_READY\"}");
        }
        /* Explicit new START; never repeat this command in the heartbeat loop. */
        set_var_is_mode_manual(true);
        set_var_is_mode_manual(false);
        gateway_note_user_mode(true);
        char start_cmd[80];
        snprintf(start_cmd,sizeof(start_cmd),"STOP\nMODE:MANUAL\nADAS:ON\nMODE:AUTO\nAEBTEST:START:%d\n",speed);
        if (gateway_uart_send(start_cmd) != (int)strlen(start_cmd)) {
            set_var_is_mode_manual(true);
            gateway_uart_send("STOP\nMODE:MANUAL\n");
            httpd_resp_set_type(req,"application/json");
            return httpd_resp_sendstr(req,"{\"ok\":false,\"reason\":\"UART_START_FAILED\"}");
        }
        int left=-speed,right=-speed;
        portENTER_CRITICAL(&state_lock);
        s_manual_driving = false;
        g_steering_requested = 0.0f;
        g_steering_effective = (speed > 0) ? ((float)(right - left) / (float)speed) : 0.0f;
        g_throttle_cmd = (float)speed / 45.0f;
        if (g_throttle_cmd > 1.0f) g_throttle_cmd = 1.0f;
        g_human_cmd = g_steering_effective;
        g_last_manual_left = left;
        g_last_manual_right = right;
        g_last_cmd_id = (uint32_t)command_id;
        g_last_cmd_ts_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_last_cmd_valid = true;
        strncpy(s_control_source, "AEB_TEST", sizeof(s_control_source) - 1);
        strncpy(s_control_mode, "AUTO", sizeof(s_control_mode) - 1);
        s_test_session=command_id;
        s_test_start_ms=s_test_keep_ms=(uint32_t)(esp_timer_get_time()/1000ULL);
        s_test_tx_ms=s_test_start_ms;
        s_test_seen_active=false;
        portEXIT_CRITICAL(&state_lock);
        char response[80];
        snprintf(response,sizeof(response),"{\"ok\":true,\"session\":%lld}",(long long)command_id);
        httpd_resp_set_type(req,"application/json");
        return httpd_resp_sendstr(req,response);
    } else {
        set_var_is_mode_manual(true);
        gateway_uart_send("ADAS:ON\nMODE:MANUAL\n");

        int left = 0, right = 0;
        if (dir == 2) {
            // Lui: xung duong (+)
            if (steer_req < 0.0f) {
                left = speed;
                right = (int)roundf((float)speed * (1.0f + steer_req));
            } else if (steer_req > 0.0f) {
                right = speed;
                left = (int)roundf((float)speed * (1.0f - steer_req));
            } else {
                left = speed;
                right = speed;
            }
            if (left > speed) left = speed;
            if (left < 0) left = 0;
            if (right > speed) right = speed;
            if (right < 0) right = 0;
        } else {
            // Tien & Re: xung am (-) [Smooth Teach Mixer - Chuan huong Trai/Phai vat ly]
            // Speed la gioi han PWM toi da.
            // Khi re chi giam PWM ben banh phia trong, khong tang ben ngoai vuot qua Speed.
            // Khong dao chieu banh khi vua tien vua re (PWM luon <= 0).
            if (steer_req < 0.0f) {
                // Re Trai: Banh trai giu -Speed, banh phai giam PWM
                left = -speed;
                right = -(int)roundf((float)speed * (1.0f + steer_req));
            } else if (steer_req > 0.0f) {
                // Re Phai: Banh phai giu -Speed, banh trai giam PWM
                right = -speed;
                left = -(int)roundf((float)speed * (1.0f - steer_req));
            } else {
                left = -speed;
                right = -speed;
            }
            if (left < -speed) left = -speed;
            if (left > 0) left = 0;
            if (right < -speed) right = -speed;
            if (right > 0) right = 0;
        }

        bool assisted = false;
        bool assist_stop = false;
        gateway_snapshot_t assist_snapshot;
        gateway_state_snapshot(&assist_snapshot);
        portENTER_CRITICAL(&state_lock);
        if (dir == 1 && fabsf(steer_req) < 0.01f) {
            uint32_t now_t = (uint32_t)(esp_timer_get_time() / 1000ULL);
            bool fresh = s_assist_valid && (uint32_t)(now_t - s_assist_trim_ms) <= 500U &&
                assist_snapshot.ecu_online && gateway_web_lka_generation(s_assist_generation);
            if (s_assist_blocked || (s_assist_enabled && !fresh)) {
                s_assist_blocked = true;
                s_assist_forward_active = false;
                assist_stop = true;
                left = 0;
                right = 0;
            } else if (s_assist_enabled) {
                assist_mix_forward(speed, s_assist_trim, &left, &right);
                s_assist_forward_active = true;
                assisted = true;
            } else {
                s_assist_forward_active = false;
            }
        } else {
            /* Explicit manual steering/reverse retains existing priority. */
            s_assist_forward_active = false;
        }
        portEXIT_CRITICAL(&state_lock);

        float steer_eff = 0.0f;
        if (speed > 0) {
            if (dir == 2) {
                steer_eff = (float)(right - left) / (float)speed;
            } else {
                steer_eff = (float)(left - right) / (float)speed;
            }
        }
        if (steer_eff < -1.0f) steer_eff = -1.0f;
        if (steer_eff > 1.0f) steer_eff = 1.0f;

        portENTER_CRITICAL(&state_lock);
        /* Revalidate KEEP after the mixer; watchdog may have expired meanwhile. */
        if (hold_keep && (s_manual_hold_session == 0 ||
            hold_token != (double)s_manual_hold_session || !s_manual_driving ||
            (uint32_t)(esp_timer_get_time()/1000ULL) - s_manual_cmd_received_ms > 500U)) {
            portEXIT_CRITICAL(&state_lock);
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req, "{\"ok\":false,\"reason\":\"HOLD_EXPIRED\"}");
        }
        s_manual_hold_session = assist_stop ? 0 : hold_start ? command_id :
                                hold_keep ? s_manual_hold_session : 0;
        s_manual_driving = !assist_stop;
        s_manual_cmd_received_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_steering_requested = steer_req;
        g_steering_effective = steer_eff;
        g_throttle_cmd = assist_stop ? 0.0f : (float)speed / 45.0f;
        if (g_throttle_cmd > 1.0f) g_throttle_cmd = 1.0f;
        g_human_cmd = steer_eff;
        g_last_manual_left = left;
        g_last_manual_right = right;
        g_last_cmd_id = (uint32_t)command_id;
        g_last_cmd_ts_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_last_cmd_valid = true;
        strncpy(s_control_source, assist_stop ? "ASSIST_STOP" : (assisted ? "MURTAZA_ASSIST" : "CYD_JOYSTICK"), sizeof(s_control_source) - 1);
        strncpy(s_control_mode, "MANUAL", sizeof(s_control_mode) - 1);
        portEXIT_CRITICAL(&state_lock);

        if (assist_stop) {
            gateway_uart_send("STOP\n");
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req, "{\"ok\":true,\"assist_blocked\":true}");
        }
        snprintf(cmd, sizeof(cmd), "M:%d,%d\n", left, right);
        if (gateway_uart_send(cmd) != (int)strlen(cmd) && (hold_start || hold_keep)) {
            portENTER_CRITICAL(&state_lock);
            s_manual_hold_session = 0;
            s_manual_driving = false;
            portEXIT_CRITICAL(&state_lock);
            gateway_uart_send("STOP\n");
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req, "{\"ok\":false,\"reason\":\"HOLD_UART_FAILED\"}");
        }
        ESP_LOGI(TAG, "HTTP Manual -> %s (steer_req=%.2f, eff=%.2f)", cmd, steer_req, steer_eff);
        if (hold_start || hold_keep) {
            char response[96];
            snprintf(response, sizeof(response), "{\"ok\":true,\"hold_session\":%lld}",
                     (long long)(hold_start ? command_id : (int64_t)hold_token));
            httpd_resp_set_type(req, "application/json");
            return httpd_resp_sendstr(req, response);
        }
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

    // 5. PWM phai la so nguyen trong [-50, 50] (am = tien, duong = lui, hoac 0 khi STOP)
    double lv = left->valuedouble;
    double rv = right->valuedouble;

    if (!(lv >= -50.0 && lv <= 50.0 &&
          rv >= -50.0 && rv <= 50.0)) {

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
    const cJSON *epoch=cJSON_GetObjectItemCaseSensitive(root,"auto_epoch");
    bool epoch_valid=cJSON_IsNumber(epoch) && isfinite(epoch->valuedouble);
    double requested_epoch=epoch_valid?epoch->valuedouble:-1;

    // STOP / disabled phai luu PWM = 0
    if (!requested_enabled) {
        l = 0;
        r = 0;
    }

    cJSON_Delete(root);

    // 6. Cap nhat trang thai nguyen tu
    bool accepted = false;
    const char *reason = "ACCEPTED";
    uint32_t stored_seq;
    int stored_left;
    int stored_right;
    bool stored_enabled;

    uint32_t now =
        (uint32_t)(esp_timer_get_time() / 1000ULL);

    portENTER_CRITICAL(&state_lock);

    if (requested_enabled) {
        reason = "AEB_TEST_ONLY";
    }

    // Khong cho sequence cu duoc chap nhan lai
    // sau khi watchdog 500ms het han.
    if (!requested_enabled) {

        if (seq > s_lane_sequence) s_lane_sequence = seq;
        s_lane_enabled = requested_enabled;
        if (requested_enabled) s_auto_has_command=true;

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

    /* Disabled/STOP is immediate, including stale-sequence STOP. */
    /* Legacy lane disable only invalidates lane data; it does not own AEB test. */
    (void)requested_epoch;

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
        reason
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
    char json[640];
    snprintf(json, sizeof(json),
        "{\"device\":\"esp32-cyd\",\"firmware\":\"cyd-adas-idf-v1\","
        "\"device_id\":\"%02x:%02x:%02x:%02x:%02x:%02x\",\"uptime_s\":%llu,"
        "\"server_online\":%s,\"camera_known\":%s,\"camera_online\":%s,\"status_updates\":%lu,\"free_internal_heap\":%u,\"min_internal_heap\":%u,\"largest_internal_block\":%u,\"ap_clients\":%u,\"sta_connected\":%s}",
        mac[0],mac[1],mac[2],mac[3],mac[4],mac[5],
        (unsigned long long)(esp_timer_get_time()/1000000ULL),
        status.server_online?"true":"false",status.camera_known?"true":"false",
        status.camera_online?"true":"false",(unsigned long)status.status_ok,(unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),(unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),(unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),gateway_wifi_ap_client_count(),gateway_wifi_connected()?"true":"false");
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
    bool is_man = get_var_is_mode_manual();
    char *resp_buf = (char *)malloc(1024);
    if (!resp_buf) {
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "OOM");
    }
    portENTER_CRITICAL(&state_lock);
    float st_req = g_steering_requested;
    float st_eff = g_steering_effective;
    float th_cmd = g_throttle_cmd;
    float h_cmd = g_human_cmd;
    int ml = g_last_manual_left;
    int mr = g_last_manual_right;
    uint32_t cid = g_last_cmd_id;
    uint32_t cts = g_last_cmd_ts_ms;
    bool cvalid = g_last_cmd_valid;
    char csrc[24];
    strncpy(csrc, s_control_source, sizeof(csrc) - 1);
    csrc[sizeof(csrc) - 1] = 0;
    char cmode[16];
    strncpy(cmode, s_control_mode, sizeof(cmode) - 1);
    cmode[sizeof(cmode) - 1] = 0;
    portEXIT_CRITICAL(&state_lock);

    snprintf(resp_buf, 1024,
             "{\"ok\":true,\"ai_enabled\":%s,\"aeb\":%s,\"ldw\":%s,\"fcw\":%s,\"lka\":%s,\"manual_mode\":%s,"
             "\"steering_requested\":%.3f,\"steering_effective\":%.3f,\"throttle_cmd\":%.3f,\"human_cmd\":%.3f,"
             "\"manual_left\":%d,\"manual_right\":%d,\"command_id\":%lu,\"command_ts_ms\":%lu,"
             "\"control_source\":\"%s\",\"control_mode\":\"%s\",\"command_valid\":%s,\"firmware_version\":\"cyd-adas-v3.0-auto-web\",\"auto_epoch\":%lu}",
             ai_req ? "true" : "false",
             get_var_adas_aeb() ? "true" : "false",
             get_var_adas_ldw() ? "true" : "false",
             get_var_adas_fcw() ? "true" : "false",
             get_var_adas_lka() ? "true" : "false",
             is_man ? "true" : "false",
             st_req, st_eff, th_cmd, h_cmd, ml, mr,
             (unsigned long)cid, (unsigned long)cts,
             csrc, cmode, cvalid ? "true" : "false", (unsigned long)s_auto_epoch);
    esp_err_t res = httpd_resp_sendstr(req, resp_buf);
    free(resp_buf);
    return res;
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

static esp_err_t fcw_post_handler(httpd_req_t *req) {
    char token[65];
    if (!*GATEWAY_PAIRING_TOKEN ||
        httpd_req_get_hdr_value_str(req, "X-ADAS-Key", token, sizeof(token)) != ESP_OK ||
        strcmp(token, GATEWAY_PAIRING_TOKEN) != 0)
        return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "Pairing required");
    char buf[160];
    if (req->content_len == 0 || req->content_len >= sizeof(buf))
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid FCW length");
    size_t used = 0;
    while (used < req->content_len) {
        int n = httpd_req_recv(req, buf + used, req->content_len - used);
        if (n <= 0) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Incomplete FCW");
        used += (size_t)n;
    }
    buf[used] = '\0';
    cJSON *root = cJSON_Parse(buf);
    if (!root) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    cJSON *st = cJSON_GetObjectItemCaseSensitive(root, "state");
    cJSON *act = cJSON_GetObjectItemCaseSensitive(root, "active");
    if (!cJSON_IsString(st) || !cJSON_IsBool(act)) {
        cJSON_Delete(root);
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Expected state and active");
    }
    int level = strcmp(st->valuestring, "DANGER") == 0 ? 2 :
                strcmp(st->valuestring, "WARNING") == 0 ? 1 : 0;
    bool known = level || strcmp(st->valuestring, "SAFE") == 0 ||
                 strcmp(st->valuestring, "CLEAR") == 0;
    bool active = cJSON_IsTrue(act);
    cJSON_Delete(root);
    if (!known || active != (level != 0))
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid FCW state");
    gateway_state_set_fcw(get_var_adas_fcw() ? level : 0);
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, "{\"ok\":true}");
}

static esp_err_t assist_trim_post_handler(httpd_req_t *req) {
    char token[65];
    if (!*GATEWAY_PAIRING_TOKEN ||
        httpd_req_get_hdr_value_str(req, "X-ADAS-Key", token, sizeof(token)) != ESP_OK ||
        strcmp(token, GATEWAY_PAIRING_TOKEN) != 0)
        return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "Pairing required");
    char buf[160];
    if (req->content_len == 0 || req->content_len >= sizeof(buf))
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid assist length");
    size_t used = 0;
    while (used < req->content_len) {
        int n = httpd_req_recv(req, buf + used, req->content_len - used);
        if (n <= 0) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Incomplete assist");
        used += (size_t)n;
    }
    buf[used] = '\0';
    cJSON *root = cJSON_Parse(buf);
    if (!root) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    cJSON *e = cJSON_GetObjectItem(root, "enabled");
    cJSON *v = cJSON_GetObjectItem(root, "valid");
    cJSON *t = cJSON_GetObjectItem(root, "trim");
    if (!cJSON_IsBool(e) || !cJSON_IsBool(v) || !cJSON_IsNumber(t) ||
        !isfinite(t->valuedouble) || t->valuedouble < -15.0 ||
        t->valuedouble > 15.0 || floor(t->valuedouble) != t->valuedouble) {
        cJSON_Delete(root);
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Expected enabled, valid, trim");
    }
    bool enabled = cJSON_IsTrue(e);
    uint32_t generation = 0;
    if (enabled) {
        const cJSON *g = cJSON_GetObjectItemCaseSensitive(root, "generation");
        if (!cJSON_IsNumber(g) || !isfinite(g->valuedouble) ||
            g->valuedouble < 0.0 || g->valuedouble > UINT32_MAX ||
            floor(g->valuedouble) != g->valuedouble) {
            cJSON_Delete(root);
            return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid LKA generation");
        }
        generation = (uint32_t)g->valuedouble;
        gateway_snapshot_t snap;
        gateway_state_snapshot(&snap);
        if (!snap.ecu_online || !gateway_web_lka_generation(generation)) {
            cJSON_Delete(root);
            return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "LKA session unavailable");
        }
    }
    bool valid = enabled && cJSON_IsTrue(v);
    int trim = valid ? t->valueint : 0;
    cJSON_Delete(root);

    bool blocked, active;
    int left, right;
    portENTER_CRITICAL(&state_lock);
    if (s_assist_forward_active && (!enabled || !valid ||
        (uint32_t)((uint32_t)(esp_timer_get_time()/1000ULL) - s_assist_trim_ms) > 500U))
        s_assist_blocked = true;
    s_assist_enabled = enabled;
    s_assist_generation = generation;
    s_assist_valid = valid;
    s_assist_trim = trim;
    s_assist_trim_ms = (uint32_t)(esp_timer_get_time()/1000ULL);
    blocked = s_assist_blocked;
    active = s_assist_forward_active && !blocked;
    left = g_last_manual_left;
    right = g_last_manual_right;
    portEXIT_CRITICAL(&state_lock);
    /* No motor command or manual watchdog refresh in this endpoint. */
    char reply[224];
    snprintf(reply, sizeof(reply),
        "{\"ok\":true,\"enabled\":%s,\"valid\":%s,\"trim\":%d,"
        "\"blocked\":%s,\"active\":%s,\"cyd_cmd_left\":%d,\"cyd_cmd_right\":%d}",
        enabled?"true":"false", valid?"true":"false", trim,
        blocked?"true":"false", active?"true":"false", left, right);
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, reply);
}

/* Diagnostic echo only: never touches control state, UART or watchdog lease. */
#if CONFIG_HTTPD_WS_SUPPORT
/* Only accepts a lease refresh for an existing explicit HTTP START. */
static esp_err_t auto_ws_keep(httpd_req_t *req) {
    if (req->method == HTTP_GET) return ESP_OK;
    httpd_ws_frame_t frame={0};
    esp_err_t err=httpd_ws_recv_frame(req,&frame,0);
    if (err!=ESP_OK) return err;
    if (frame.type!=HTTPD_WS_TYPE_TEXT || !frame.final || frame.len<1U || frame.len>64U)
        return ESP_ERR_INVALID_ARG;
    uint8_t buf[65]={0};
    frame.payload=buf;
    err=httpd_ws_recv_frame(req,&frame,frame.len);
    if (err!=ESP_OK) return err;
    /* Decimal session ID only, exact integer within JS safe range. */
    uint64_t id=0;
    bool valid=frame.len<=16U;
    for(size_t i=0;valid && i<frame.len;++i) {
        if(buf[i]<'0'||buf[i]>'9') {valid=false;break;}
        id=id*10U+(uint64_t)(buf[i]-'0');
    }
    bool accepted=valid && id>0 && id<=9007199254740991ULL &&
        auto_lease_refresh((double)id);
    const char *reply=accepted?"OK":"REJECT";
    httpd_ws_frame_t ack={0};
    ack.type=HTTPD_WS_TYPE_TEXT;
    ack.payload=(uint8_t *)reply;
    ack.len=strlen(reply);
    return httpd_ws_send_frame(req,&ack);
}

static esp_err_t diag_ws_echo(httpd_req_t *req) {
    if (req->method == HTTP_GET) return ESP_OK;
    httpd_ws_frame_t frame = {0};
    esp_err_t err = httpd_ws_recv_frame(req, &frame, 0);
    if (err != ESP_OK) return err;
    /* Fixed small binary frame; reject oversized or fragmented input. */
    if (frame.len != 8U || frame.type != HTTPD_WS_TYPE_BINARY || !frame.final)
        return ESP_ERR_INVALID_ARG;
    uint8_t payload[8];
    frame.payload = payload;
    err = httpd_ws_recv_frame(req, &frame, sizeof(payload));
    if (err != ESP_OK) return err;
    return httpd_ws_send_frame(req, &frame);
}
#endif

static esp_err_t diag_http_echo(httpd_req_t *req) {
    if (req->content_len != 8U)
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Expected 8 bytes");
    char payload[8];
    size_t used = 0;
    while (used < sizeof(payload)) {
        int n = httpd_req_recv(req, payload + used, sizeof(payload) - used);
        if (n <= 0) return ESP_FAIL;
        used += (size_t)n;
    }
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, payload, sizeof(payload));
}

esp_err_t gateway_http_start(void) {
    if (server) return ESP_OK;
    load_steer_trim();
    httpd_config_t cfg=HTTPD_DEFAULT_CONFIG();
    cfg.max_uri_handlers = 23;
    cfg.stack_size=8192; cfg.max_open_sockets=7; cfg.lru_purge_enable=true;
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
    httpd_uri_t get_status={.uri="/status",.method=HTTP_GET,.handler=status_handler};
    httpd_uri_t post_status={.uri="/status",.method=HTTP_POST,.handler=status_handler};

    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&get));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&post));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&alert_uri));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&root_page));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&car_status));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&car_ctrl));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&lane_ctrl));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&get_status));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server,&post_status));
    extern esp_err_t voice_http_register(httpd_handle_t server);
    esp_err_t voice_err=voice_http_register(server);
    if(voice_err!=ESP_OK)ESP_LOGW(TAG,"Voice HTTP unavailable: %s",esp_err_to_name(voice_err));
    httpd_uri_t u_assist = {.uri="/api/car/assist_trim", .method=HTTP_POST, .handler=assist_trim_post_handler};
    esp_err_t assist_err = httpd_register_uri_handler(server, &u_assist);
    if (assist_err != ESP_OK)
        ESP_LOGE(TAG, "LKA assist HTTP registration failed: %s", esp_err_to_name(assist_err));
    httpd_uri_t u_fcw = {.uri="/api/adas/fcw", .method=HTTP_POST, .handler=fcw_post_handler};
    esp_err_t fcw_err = httpd_register_uri_handler(server, &u_fcw);
    if (fcw_err != ESP_OK)
        ESP_LOGW(TAG, "FCW HTTP registration failed: %s", esp_err_to_name(fcw_err));
    esp_err_t web_err=gateway_web_register(server);
    if (web_err != ESP_OK) ESP_LOGW(TAG,"Web camera or signals unavailable: %s",esp_err_to_name(web_err));
    /* Register last so optional diagnostics cannot displace production routes. */
    httpd_uri_t diag_http = {.uri="/api/diag/echo", .method=HTTP_POST, .handler=diag_http_echo};
    esp_err_t diag_err = httpd_register_uri_handler(server, &diag_http);
    if (diag_err != ESP_OK) ESP_LOGW(TAG, "Diagnostic HTTP unavailable: %s", esp_err_to_name(diag_err));
#if CONFIG_HTTPD_WS_SUPPORT
    httpd_uri_t auto_ws = {.uri="/api/car/auto_keep_ws", .method=HTTP_GET, .handler=auto_ws_keep, .is_websocket=true};
    esp_err_t auto_ws_err=httpd_register_uri_handler(server,&auto_ws);
    if(auto_ws_err!=ESP_OK) ESP_LOGE(TAG,"AUTO WS lease unavailable: %s",esp_err_to_name(auto_ws_err));
    else ESP_LOGI(TAG,"AUTO WS lease ready");
    httpd_uri_t diag_ws = {.uri="/api/diag/ws", .method=HTTP_GET, .handler=diag_ws_echo, .is_websocket=true};
    diag_err = httpd_register_uri_handler(server, &diag_ws);
    if (diag_err != ESP_OK) ESP_LOGW(TAG, "Diagnostic WS unavailable: %s", esp_err_to_name(diag_err));
    else ESP_LOGI(TAG, "Diagnostic WS echo ready (no control authority)");
#else
    ESP_LOGW(TAG, "Diagnostic WS disabled: enable CONFIG_HTTPD_WS_SUPPORT");
#endif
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

void gateway_auto_watchdog_check(void) {
    gateway_snapshot_t snap; gateway_state_snapshot(&snap);
    bool confirmed=gateway_web_aeb_confirmed();
    bool send_keep=false;
    const char *reason=NULL;
    portENTER_CRITICAL(&state_lock);
    uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
    if (!s_mode_manual && s_test_session) {
        if (!confirmed || !snap.ecu_online || !snap.aeb_test_ms ||
            now-snap.aeb_test_ms > 350U) reason="ECU_OR_AEB_FAULT";
        else if (s_test_seen_active && snap.aeb_test_state==2U) reason="AEB_STOP";
        else if (s_test_seen_active && snap.aeb_test_state==3U) reason="SENSOR_FAULT";
        else if (now-s_test_keep_ms > 500U) reason="AUTO_WATCHDOG";
        else if (snap.aeb_test_state == 1U) s_test_seen_active=true;
        else if (s_test_seen_active || now-s_test_start_ms > 500U) {
            reason=snap.aeb_test_state==2U ? "AEB_STOP" :
                   snap.aeb_test_state==3U ? "SENSOR_FAULT" :
                   snap.aeb_test_state==5U ? "AUTO_WATCHDOG" : "TEST_STOP";
        }
        if (reason) {
            s_test_session=0; s_user_requested_auto=false; s_auto_stop_reason=reason;
        } else if (now-s_test_tx_ms >= 100U) {
            s_test_tx_ms=now; send_keep=true;
        }
    }
    portEXIT_CRITICAL(&state_lock);
    if (reason) {
        set_var_is_mode_manual(true);
        gateway_uart_send("STOP\nMODE:MANUAL\n");
    } else if (send_keep) {
        gateway_uart_send("AEBTEST:KEEP\n");
    }
}

uint32_t gateway_auto_epoch_get(void) {
    uint32_t epoch;portENTER_CRITICAL(&state_lock);epoch=s_auto_epoch;portEXIT_CRITICAL(&state_lock);return epoch;
}

/* Observation-only accessor, no actuator side effects. */
bool gateway_voice_aeb_applied(void) {
    bool active;
    portENTER_CRITICAL(&state_lock);
    active=s_mode_manual && strcmp(s_auto_stop_reason,"AEB_STOP")==0;
    portEXIT_CRITICAL(&state_lock);
    return active;
}

/* CYD_LKA_SESSION_V1 */

/* CYD_COMBINED_ADAS_POLL_V1 */

/* Read-only observation of a currently applied nonzero LKA correction. */
bool gateway_voice_lka_applied(void) {
    gateway_snapshot_t snap; gateway_state_snapshot(&snap);
    uint32_t now = (uint32_t)(esp_timer_get_time()/1000ULL);
    portENTER_CRITICAL(&state_lock);
    bool active = s_mode_manual && s_manual_driving && s_assist_forward_active &&
        s_assist_enabled && s_assist_valid && !s_assist_blocked &&
        (uint32_t)(now - s_assist_trim_ms) <= 500U &&
        (uint32_t)(now - s_manual_cmd_received_ms) <= 500U &&
        g_last_manual_left != g_last_manual_right &&
        gateway_web_lka_generation(s_assist_generation);
    portEXIT_CRITICAL(&state_lock);
    return active && snap.ecu_online && snap.aeb_test_ms &&
        (uint32_t)(now - snap.aeb_test_ms) <= 350U &&
        snap.applied_left != snap.applied_right &&
        snap.applied_left <= 0 && snap.applied_right <= 0 &&
        !(snap.brake_valid && snap.brake_active);
}
