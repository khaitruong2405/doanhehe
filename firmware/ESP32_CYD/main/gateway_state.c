#include "gateway_state.h"
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "esp_timer.h"

static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static gateway_snapshot_t state;
static int s_override_alert_id = 0;
static uint32_t s_override_alert_expire_ms = 0;
static int fcw_level;
static uint32_t fcw_until;
static uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000ULL); }

void gateway_state_set_alert(int alert_id, uint32_t hold_ms) {
    portENTER_CRITICAL(&state_lock);
    s_override_alert_id = alert_id;
    s_override_alert_expire_ms = now_ms() + hold_ms;
    portEXIT_CRITICAL(&state_lock);
}

int gateway_state_get_active_alert(void) {
    int id = 0;
    portENTER_CRITICAL(&state_lock);
    if (s_override_alert_id > 0 && now_ms() < s_override_alert_expire_ms) {
        id = s_override_alert_id;
    } else {
        s_override_alert_id = 0;
    }
    portEXIT_CRITICAL(&state_lock);
    return id;
}

void gateway_state_set_fcw(int level) {
    portENTER_CRITICAL(&state_lock);
    fcw_level = level == 1 || level == 2 ? level : 0;
    fcw_until = now_ms() + 1500U;
    portEXIT_CRITICAL(&state_lock);
}

int gateway_state_get_fcw(void) {
    portENTER_CRITICAL(&state_lock);
    int level = (int32_t)(fcw_until - now_ms()) > 0 ? fcw_level : 0;
    portEXIT_CRITICAL(&state_lock);
    return level;
}

void gateway_state_init(void) {
    portENTER_CRITICAL(&state_lock);
    memset(&state, 0, sizeof(state));
    state.dist_fl = state.dist_fr = state.dist_fc = 999;
    state.fcw_radar_cm = 999;
    fcw_level = 0; fcw_until = 0;
    state.distance_cm = state.rear_distance_cm = 999;
    portEXIT_CRITICAL(&state_lock);
}

void gateway_state_note_tx(void) {
    portENTER_CRITICAL(&state_lock);
    state.tx_frames++;
    portEXIT_CRITICAL(&state_lock);
}

void gateway_state_on_line(const char *line) {
    if (!line || !*line) return;
    int distance = -1;
    int fl = -1, fr = -1, fc = -1;
    int alert_num = -1;
    int test_state = -1, test_l = 0, test_r = 0, test_detail = 0, test_pwm = 0, test_hybrid = 0;
    unsigned ttc_index;
    unsigned long ttc_stamp, ttc_dist, ttc_rel, ttc_stat;
    long ttc_speed;
    unsigned diag_kind, diag_index;
    unsigned long dv[13];
    int diag_end=0;

    portENTER_CRITICAL(&state_lock);
    state.rx_frames++;

    if (strcmp(line, "HB:L151") == 0 || strcmp(line, "ACK:F103") == 0 || strncmp(line, "DIST:", 5) == 0 || strncmp(line, "RADAR:", 6) == 0) {
        state.last_heartbeat_ms = now_ms();
    }

    if (sscanf(line, "ALERT:%d", &alert_num) == 1 && alert_num >= 1 && alert_num <= 8) {
        s_override_alert_id = alert_num;
        s_override_alert_expire_ms = now_ms() + 2500;
    } else if (strcmp(line, "LANE:LEFT") == 0 || strcmp(line, "LANE:L") == 0) {
        s_override_alert_id = 6; // Canh bao lech lan trai
        s_override_alert_expire_ms = now_ms() + 2500;
    } else if (strcmp(line, "LANE:RIGHT") == 0 || strcmp(line, "LANE:R") == 0) {
        s_override_alert_id = 7; // Canh bao lech lan phai
        s_override_alert_expire_ms = now_ms() + 2500;
    } else if (strcmp(line, "LANE:OK") == 0 || strcmp(line, "ALERT:CLEAR") == 0) {
        s_override_alert_id = 1;
        s_override_alert_expire_ms = now_ms() + 1000;
    } else if (sscanf(line, "DIST:%d", &distance) == 1) {
        state.radar_clear = distance == 401;
        if (distance >= 0 && distance <= 400) {
            state.distance_cm = distance;
            state.distance_valid = true;
        } else {
            state.distance_cm = 999;
            state.distance_valid = false;
        }
    } else if (sscanf(line, "RADAR:%d,%d,%d", &fl, &fr, &fc) == 3) {
        /* Wire order: left PB15/PA8, right PB10/PB11, center PB6/PB7. */
        state.dist_fl = fl;
        state.dist_fr = fr;
        state.dist_fc = fc;
        /* 401: completed out-of-range echo; 999: unknown/fault. */
        bool complete = fl >= 2 && fl <= 401 &&
                        fr >= 2 && fr <= 401 &&
                        fc >= 2 && fc <= 401;

        int min_obj = 999;
        if (fl >= 2 && fl <= 400 && fl < min_obj) min_obj = fl;
        if (fr >= 2 && fr <= 400 && fr < min_obj) min_obj = fr;
        if (fc >= 2 && fc <= 400 && fc < min_obj) min_obj = fc;

        /* F103 RADAR fields already enforce accepted-sample age. DIST can
         * arrive independently and must not overwrite this FCW snapshot. */
        state.fcw_radar_rx_ms = now_ms();
        state.fcw_radar_complete = complete;
        state.fcw_radar_cm = min_obj <= 400 ? min_obj : (complete ? 401 : 999);
        if (min_obj <= 400) {
            /* Preserve the measured obstacle; never mark a partial scan clear. */
            state.distance_valid = true;
            state.distance_cm = min_obj;
            state.radar_clear = false;
        } else {
            state.distance_valid = complete;
            state.distance_cm = complete ? 401 : 999;
            state.radar_clear = complete;
        }
        state.rear_distance_cm = 999;
        state.rear_valid = false;
        state.rear_alert = false;
    } else if (sscanf(line,"RDIAG:%u,%u,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu%n",
                      &diag_kind,&diag_index,&dv[0],&dv[1],&dv[2],&dv[3],&dv[4],&dv[5],
                      &dv[6],&dv[7],&dv[8],&dv[9],&dv[10],&dv[11],&dv[12],&diag_end)==15 &&
               diag_kind<2U && diag_index<3U && line[diag_end]=='\0' &&
               dv[1]<=7U && dv[6]<=5U && (diag_kind ? dv[0]!=0U && dv[1]!=0U : dv[0]==0U && dv[1]==0U)) {
        for (unsigned i=0;i<13U;++i) state.radar_diag[diag_kind][diag_index][i]=(uint32_t)dv[i];
        state.radar_diag_rx[diag_kind][diag_index]=now_ms();
    } else if (sscanf(line,"TTC:%u,%lu,%lu,%ld,%lu,%lu",&ttc_index,&ttc_stamp,&ttc_dist,&ttc_speed,&ttc_rel,&ttc_stat)==6 &&
               ttc_index<3U) {
        state.ttc[ttc_index]=(gateway_ttc_sample_t){
            (uint32_t)ttc_stamp,(uint32_t)ttc_dist,(int32_t)ttc_speed,
            (uint32_t)ttc_rel,(uint32_t)ttc_stat,now_ms()};
    } else if (sscanf(line, "AEBTEST:%d,%d,%d,%d,%d,%d", &test_state, &test_l, &test_r,
                     &test_detail, &test_pwm, &test_hybrid) == 6 &&
               test_state >= 0 && test_state <= 5 && test_l >= -100 && test_l <= 100 &&
               test_r >= -100 && test_r <= 100 && test_detail >= 0 && test_detail <= 6 &&
               test_pwm >= 0 && test_pwm <= 50 && (test_hybrid==0 || test_hybrid==1)) {
        state.aeb_test_state = (uint8_t)test_state;
        state.aeb_test_detail = (uint8_t)test_detail;
        state.aeb_test_pwm = (uint8_t)test_pwm;
        state.aeb_ttc_actuation = test_hybrid!=0;
        state.applied_left = test_l; state.applied_right = test_r;
        state.aeb_test_ms = now_ms();
    } else if (strcmp(line, "MOTOR:RUN") == 0 || strcmp(line, "MOTOR:STOP") == 0) {
        state.motor_running = strcmp(line, "MOTOR:RUN") == 0;
        state.motor_valid = true;
    } else if (strcmp(line, "BRAKE:ON") == 0 || strcmp(line, "BRAKE:OFF") == 0) {
        state.brake_active = strcmp(line, "BRAKE:ON") == 0;
        state.brake_valid = true;
    } else if (strcmp(line, "HB:L151") != 0 && strcmp(line, "ACK:F103") != 0 && strncmp(line, "DIST:", 5) != 0 && strncmp(line, "RADAR:", 6) != 0) {
        state.invalid_frames++;
    }
    portEXIT_CRITICAL(&state_lock);
}

void gateway_state_snapshot(gateway_snapshot_t *out) {
    if (!out) return;
    portENTER_CRITICAL(&state_lock);
    *out = state;
    portEXIT_CRITICAL(&state_lock);
    out->ecu_online = out->last_heartbeat_ms != 0 && (uint32_t)(now_ms() - out->last_heartbeat_ms) <= 3000U;
    if (!out->ecu_online) {
        out->radar_clear=false;
        out->distance_valid = false;
        out->rear_valid = false;
        out->rear_alert = false;
        out->motor_valid = false;
        out->brake_valid = false;
    }
}
