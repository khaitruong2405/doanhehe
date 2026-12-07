#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint32_t sample_ms, distance_cm;
    int32_t closing_mm_s;
    uint32_t relative_ms, stationary_ms, received_ms;
} gateway_ttc_sample_t;

typedef struct {
    bool ecu_online;
    bool distance_valid;
    uint32_t fcw_radar_rx_ms;
    int fcw_radar_cm;
    bool fcw_radar_complete;
    bool radar_clear; /* 401 sentinel: all completed echoes beyond measurement range. */
    int distance_cm;
    bool rear_valid;
    int rear_distance_cm;
    bool rear_alert;
    int dist_fl;
    int dist_fr;
    int dist_fc; /* Third RADAR field: front center PB6/PB7. */
    bool motor_valid;
    bool motor_running;
    bool brake_valid;
    bool brake_active;
    uint8_t aeb_test_state, aeb_test_detail, aeb_test_pwm;
    bool aeb_ttc_actuation;
    int applied_left, applied_right;
    uint32_t aeb_test_ms;
    gateway_ttc_sample_t ttc[3];
    /* RDIAG values: seq, mask, tick, effective, stored, raw, status, echo,
       age, attempts, valid, no_rise, no_fall. Local receive time is separate. */
    uint32_t radar_diag[2][3][13];
    uint32_t radar_diag_rx[2][3];
    uint32_t rx_frames;
    uint32_t tx_frames;
    uint32_t invalid_frames;
    uint32_t last_heartbeat_ms;
} gateway_snapshot_t;

void gateway_state_init(void);
void gateway_state_on_line(const char *line);
void gateway_state_snapshot(gateway_snapshot_t *out);
void gateway_state_note_tx(void);
void gateway_state_set_alert(int alert_id, uint32_t hold_ms);
int gateway_state_get_active_alert(void);
/* FCW-only state; independent of generic alert and actuation. */
void gateway_state_set_fcw(int level);
int gateway_state_get_fcw(void);

