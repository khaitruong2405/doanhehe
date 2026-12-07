#ifndef RADAR_H
#define RADAR_H
#include "stm32f1xx_hal.h"
/* Bench-only build flag. Never unlock motors in an isolation image. */
#ifndef RADAR_ISOLATION_DIAGNOSTICS
#define RADAR_ISOLATION_DIAGNOSTICS 0
#endif
#if RADAR_ISOLATION_DIAGNOSTICS != 0 && RADAR_ISOLATION_DIAGNOSTICS != 1
#error Invalid RADAR_ISOLATION_DIAGNOSTICS
#endif
#define RADAR_COUNT 3U
#define RADAR_CENTER_INDEX 2U
/* Bench A/B trial: 70 ms trigger spacing; override to 60 for comparison. */
#ifndef RADAR_TRIGGER_PERIOD_MS
#define RADAR_TRIGGER_PERIOD_MS 70U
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
#define RADAR_OUTSIDE_CONFIRM_COUNT 3U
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
/* All sensors face forward: 0 LEFT PB4/PB5; 1 RIGHT PB10/PB11; 2 CENTER PB6/PB7. */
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
uint32_t Radar_FrontDistanceWithMask(uint8_t *invalid_mask);
/* Read-only diagnostic snapshot; indices LEFT, RIGHT, CENTER. */
typedef struct {
    uint32_t tick, effective_cm, stored_cm, raw_cm, status, echo_us, age_ms;
    uint32_t attempts, valid_samples, no_rise, no_fall;
} RadarDiagnostic;
extern RadarDiagnostic radar_fault_diag[RADAR_COUNT];
extern uint32_t radar_fault_seq;
extern uint8_t radar_fault_mask;
RadarDiagnostic Radar_Diagnostic(uint8_t index);
#if RADAR_ISOLATION_DIAGNOSTICS
/* Tagged diagnostic snapshot uses legacy fault telemetry fields; age_ms is
 * cumulative outside-range count ONLY in this tagged stream. */
uint8_t Radar_IsolationReport(uint8_t index, RadarDiagnostic *d, uint32_t *seq, uint8_t *mask);
#endif
void Radar_RecordFault(uint8_t invalid_mask);
uint32_t Radar_SafetyDistance(void);
uint32_t Radar_Distance(uint8_t index);
uint32_t Radar_RearDistance(void);
void Radar_OnEdge(uint16_t pin);
#endif
