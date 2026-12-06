#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

typedef struct {
    bool server_online;
    bool camera_known;
    bool camera_online;
    float camera_fps;
    int status_http_code;
    int heartbeat_http_code;
    uint32_t status_ok;
    uint32_t status_failed;
    uint32_t heartbeat_ok;
    uint32_t heartbeat_failed;
} gateway_http_status_t;

esp_err_t gateway_http_start(void);
void gateway_http_snapshot(gateway_http_status_t *out);
int gateway_get_steer_trim(void);
void gateway_set_steer_trim(int trim);
/* Returns a recent camera lane command from the authenticated Windows server. */
bool gateway_lane_command_get(int *left, int *right);
void gateway_lane_command_invalidate(void);
