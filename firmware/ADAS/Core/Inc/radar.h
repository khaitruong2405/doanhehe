#ifndef RADAR_H
#define RADAR_H
#include "stm32f1xx_hal.h"
#define RADAR_COUNT 3U
#define RADAR_CENTER_INDEX 2U
/* Experimental 60 ms trigger spacing; override to 70 for baseline. */
#ifndef RADAR_TRIGGER_PERIOD_MS
#define RADAR_TRIGGER_PERIOD_MS 60U
#endif
#if RADAR_TRIGGER_PERIOD_MS < 60U
#error Radar trigger spacing below experimental minimum
#endif
#define RADAR_INVALID 999U
/* Protocol sentinel, NOT a measured distance: completed echo beyond 400 cm. */
#define RADAR_NO_TARGET 401U
#define RADAR_CENTER_FRESH_MS 300U
#define RADAR_SIDE_FRESH_MS 400U
#define RADAR_FRESH_MS RADAR_SIDE_FRESH_MS
typedef struct {
    uint32_t distance_cm;
    uint32_t raw_cm;
    uint32_t echo_us;
    uint32_t status; /* 0 OK, 1 stuck HIGH, 2 no rise, 3 no fall, 4 invalid short pulse, 5 completed out-of-range */
    uint32_t attempts;
    uint32_t valid_samples;
    uint32_t last_update_ms;
    uint32_t batches;
} RadarReading;
/* All sensors face forward: 0 LEFT PB15/PA8; 1 RIGHT PB10/PB11; 2 CENTER PB6/PB7. */
extern volatile RadarReading radar_readings[RADAR_COUNT];
/* Center-only TTC; side entries carry distance/timestamp only. UINT32_MAX = no estimate. */
typedef struct {
    uint32_t sample_ms, distance_cm;
    int32_t closing_mm_s;
    uint32_t ttc_relative_ms, ttc_stationary_ms;
} RadarTtcShadow;
extern volatile RadarTtcShadow radar_ttc_shadow[RADAR_COUNT];
void Radar_TtcShadowUpdate(uint16_t applied_pwm_percent);
uint32_t Radar_TtcStationaryMs(uint8_t index, uint16_t pwm_percent);
/* Diagnostic only: a completed long pulse is NOT a confirmed clear road. */
extern volatile uint32_t radar_diag_complete[RADAR_COUNT];
extern volatile uint32_t radar_diag_no_fall[RADAR_COUNT];
extern volatile uint32_t radar_diag_high_us[RADAR_COUNT];
extern volatile uint32_t radar_diag_max_echo_us[RADAR_COUNT];
void Radar_Init(void);
void Radar_Process(void);
void Radar_SetEnabled(uint8_t enable);
uint32_t Radar_FrontDistance(void);
uint32_t Radar_SafetyDistance(void);
uint32_t Radar_Distance(uint8_t index);
uint32_t Radar_RearDistance(void);
void Radar_OnEdge(uint16_t pin);
#endif
