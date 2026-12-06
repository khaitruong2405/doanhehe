#pragma once
#include "voice_policy.h"
#include "esp_err.h"
#include "lvgl.h"
typedef struct { bool enabled, turns, adas; uint8_t volume; bool ready; uint32_t played, interrupted, errors; } voice_settings_t;
esp_err_t voice_manager_init(void);
void voice_event_set(voice_id_t id,bool active,uint32_t ttl_ms);
void voice_settings_get(voice_settings_t *out);
void voice_settings_set(bool enabled,int volume,bool turns,bool adas);
void voice_test(void);
void voice_hmi_init(lv_obj_t *settings_panel);
void voice_monitor_tick(void);
void voice_camera_observation(bool online,int predicted_turn,bool lane_known);
