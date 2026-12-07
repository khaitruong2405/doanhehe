#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool ecu_online;
    bool distance_valid;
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
    uint8_t aeb_test_state;
    int applied_left, applied_right;
    uint32_t aeb_test_ms;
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
