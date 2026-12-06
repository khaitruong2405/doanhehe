#pragma once
#include "voice_policy.h"
#include "esp_err.h"
#include "lvgl.h"
typedef struct {
    bool enabled,turns,adas;
    uint8_t volume;
    bool ready;
    uint32_t played,interrupted,errors;
    uint32_t submitted_samples,completed_samples,dma_stops,dma_underruns;
    uint32_t write_timeouts,partial_writes,zero_writes,drain_timeouts;
    uint32_t tests_completed,tests_rejected;
    bool test_active,beep_only,dac_enabled,gpio_low;
    int last_event;
} voice_settings_t;
typedef enum {VOICE_TEST_SILENCE=0,VOICE_TEST_SINGLE,VOICE_TEST_SEQUENCE,VOICE_TEST_BEEP} voice_test_mode_t;
esp_err_t voice_manager_init(void);
void voice_event_set(voice_id_t id,bool active,uint32_t ttl_ms);
void voice_settings_get(voice_settings_t *out);
void voice_settings_set(bool enabled,int volume,bool turns,bool adas);
void voice_output_beep_only(bool enabled);
void voice_test(void);
bool voice_test_run(voice_test_mode_t mode);
void voice_hmi_init(lv_obj_t *settings_panel);
void voice_monitor_tick(void);
void voice_camera_observation(bool online,int predicted_turn,bool lane_known);

/* Tool 1 LDW observation: side -1 left, +1 right, 0 clear/lost. */
void voice_ldw_set(int side,uint32_t ttl_ms);
int voice_ldw_side(void);
void voice_ldw_gate(bool enabled);
void voice_speaker_set_enabled(bool enabled);

bool voice_lamp_line(const char *line);
bool voice_lamp_snapshot(char *mode,uint8_t *mask);
