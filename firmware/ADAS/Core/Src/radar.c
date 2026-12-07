#include "radar.h"
#include "radar_filter.h"

typedef struct {
    GPIO_TypeDef *trig_port;
    uint16_t trig_pin;
    GPIO_TypeDef *echo_port;
    uint16_t echo_pin;
} RadarPin;
/* Installed modules: RCWL-9610A GPIO / 3.3 V on both sides;
 * classic HC-SR04 / 5 V at center. Both use TRIG/ECHO, >=10 us
 * trigger and the existing 70 ms acoustic slot. No unverified
 * model-specific no-target pulse width is assumed. */
static const RadarPin pins[RADAR_COUNT] = {
    {GPIOB, GPIO_PIN_4, GPIOB, GPIO_PIN_5},
    {GPIOB, GPIO_PIN_10, GPIOB, GPIO_PIN_11},
    {GPIOB, GPIO_PIN_6, GPIOB, GPIO_PIN_7}
};
volatile RadarReading radar_readings[RADAR_COUNT];
volatile RadarTtcShadow radar_ttc_shadow[RADAR_COUNT];
static uint32_t ttc_prev_ms[RADAR_COUNT], ttc_prev_cm[RADAR_COUNT];
static uint8_t ttc_prev_valid[RADAR_COUNT];
static void ttc_reset(uint8_t i)
{
    ttc_prev_valid[i] = 0U;
    radar_ttc_shadow[i] = (RadarTtcShadow){0U, RADAR_INVALID, 0, UINT32_MAX, UINT32_MAX};
}
static void ttc_sample(uint8_t i, uint32_t raw, uint32_t now, uint32_t status)
{
    if (status != 0U) { ttc_reset(i); return; }
    RadarTtcShadow s = {now, raw, 0, UINT32_MAX, UINT32_MAX};
    if (i != RADAR_CENTER_INDEX) {
        radar_ttc_shadow[i] = s;
        return;
    }
    uint32_t dt = now - ttc_prev_ms[i];
    if (ttc_prev_valid[i] && dt >= 70U && dt <= 600U) {
        int32_t delta = (int32_t)ttc_prev_cm[i] - (int32_t)raw;
        s.closing_mm_s = delta * 10000 / (int32_t)dt;
        if (delta >= 2 && s.closing_mm_s > 0)
            s.ttc_relative_ms = raw * 10000U / (uint32_t)s.closing_mm_s;
    }
    ttc_prev_valid[i] = 1U;
    ttc_prev_ms[i] = now;
    ttc_prev_cm[i] = raw;
    radar_ttc_shadow[i] = s;
}
uint32_t Radar_TtcStationaryMs(uint8_t i, uint16_t pwm)
{
    static const uint16_t speed[] = {167U, 199U, 223U, 260U, 304U, 343U, 362U};
    if (i!=RADAR_CENTER_INDEX || !ttc_prev_valid[i] || pwm<20U || pwm>50U) return UINT32_MAX;
    uint32_t limit=i==2U?RADAR_CENTER_FRESH_MS:RADAR_SIDE_FRESH_MS;
    if ((uint32_t)(HAL_GetTick()-radar_ttc_shadow[i].sample_ms)>limit) return UINT32_MAX;
    uint32_t v=speed[(pwm-20U+4U)/5U];
    return radar_ttc_shadow[i].distance_cm*10000U/v;
}
void Radar_TtcShadowUpdate(uint16_t pwm)
{
    uint32_t now=HAL_GetTick();
    for (uint8_t i=0U; i<RADAR_COUNT; ++i) {
        uint32_t limit=i==2U?RADAR_CENTER_FRESH_MS:RADAR_SIDE_FRESH_MS;
        if (i != RADAR_CENTER_INDEX) {
            if (now-radar_ttc_shadow[i].sample_ms>limit) ttc_reset(i);
            continue;
        }
        if (!ttc_prev_valid[i] || now-radar_ttc_shadow[i].sample_ms>limit) {
            ttc_reset(i);
            continue;
        }
        radar_ttc_shadow[i].ttc_stationary_ms=Radar_TtcStationaryMs(i,pwm);
    }
}
volatile uint32_t radar_diag_complete[RADAR_COUNT], radar_diag_no_fall[RADAR_COUNT];
volatile uint32_t radar_diag_high_us[RADAR_COUNT], radar_diag_max_echo_us[RADAR_COUNT];
static RadarFilter filters[RADAR_COUNT];
static uint32_t diag_no_rise[RADAR_COUNT];
RadarDiagnostic radar_fault_diag[RADAR_COUNT];
uint32_t radar_fault_seq;
uint8_t radar_fault_mask;
/* Late edges must not become successful samples merely because the
 * main loop has not yet serviced a timeout. Keep wire status 2/3. */
enum { PHASE_IDLE, PHASE_WAIT_RISE, PHASE_HIGH, PHASE_COMPLETE,
       PHASE_LATE_RISE, PHASE_LATE_FALL };
#define RADAR_RISE_TIMEOUT_US 30000U
#define RADAR_HIGH_TIMEOUT_US 60000U
#define RADAR_TRANSACTION_US ((RADAR_TRIGGER_PERIOD_MS-5U)*1000U)
static volatile uint8_t phase;
static volatile uint8_t active;
static volatile uint32_t rise_cycles, width_cycles, start_cycles;
static uint32_t last_trigger_ms, cycles_per_us;
static uint8_t next_sensor;
/* Preserve wire indices: LEFT=0, RIGHT=1, CENTER=2. */
static const uint8_t radar_sequence[] = {2U, 0U, 2U, 1U};
#define RADAR_SEQUENCE_COUNT (sizeof(radar_sequence) / sizeof(radar_sequence[0]))
static uint8_t radar_enabled;
static uint8_t failures[RADAR_COUNT], outside_count[RADAR_COUNT];
static uint32_t sample_ms[RADAR_COUNT];
typedef enum { RANGE_UNKNOWN, RANGE_MEASURED, RANGE_PENDING, RANGE_NO_TARGET } RangeState;
static RangeState range_state[RADAR_COUNT];
#if RADAR_ISOLATION_DIAGNOSTICS
#define ISO_WARMUP_MS 15000U
#define ISO_MEASURE_MS 60000U
#define ISO_HOLD_MS 3000U
#define ISO_TAG 0x49530000U
#define ISO_FINAL 0x100U
static const uint8_t iso_masks[] = {0U, 1U, 4U, 2U, 7U};
static uint8_t iso_started, iso_stage, iso_final;
static uint32_t iso_start_ms, iso_hold_ms;
static uint32_t iso_outside[RADAR_COUNT];
static RadarDiagnostic iso_snapshot[RADAR_COUNT];

static void iso_begin(uint8_t stage, uint32_t now)
{
    /* Called only with phase idle: no in-flight measurement crosses modes. */
    iso_stage = stage;
    iso_final = 0U;
    iso_start_ms = now;
    next_sensor = 0U;
    last_trigger_ms = now - RADAR_TRIGGER_PERIOD_MS;
    for (uint8_t i=0U; i<RADAR_COUNT; ++i) {
        radar_readings[i] = (RadarReading){.distance_cm=RADAR_INVALID, .raw_cm=RADAR_INVALID, .status=2U};
        filters[i] = (RadarFilter){0};
        ttc_reset(i);
        failures[i] = outside_count[i] = 0U;
        range_state[i] = RANGE_UNKNOWN;
        sample_ms[i] = 0U;
        diag_no_rise[i] = radar_diag_no_fall[i] = 0U;
        radar_diag_complete[i] = radar_diag_high_us[i] = radar_diag_max_echo_us[i] = 0U;
        iso_outside[i] = 0U;
    }
}

/* Stop issuing triggers at 60 s, finish outstanding echo, freeze final counts
 * for reliable transport, then advance. Final mode stays locked indefinitely. */
static uint8_t iso_allow_slot(uint32_t now)
{
    if (!iso_started) {
        iso_started = 1U;
        iso_start_ms = now;
    }
    if (iso_stage == 0U) {
        if (now-iso_start_ms < ISO_WARMUP_MS) return 0U;
        iso_begin(1U,now);
    }
    if (!iso_final && now-iso_start_ms >= ISO_MEASURE_MS) {
        if (phase != 0U) return 0U;
        for (uint8_t i=0U; i<RADAR_COUNT; ++i) {
            iso_snapshot[i] = Radar_Diagnostic(i);
            iso_snapshot[i].tick = now;
            iso_snapshot[i].age_ms = iso_outside[i];
        }
        iso_final = 1U;
        iso_hold_ms = now;
    }
    if (iso_final) {
        if (iso_stage == 4U || now-iso_hold_ms < ISO_HOLD_MS) return 0U;
        iso_begin((uint8_t)(iso_stage+1U),now);
    }
    return 1U;
}

uint8_t Radar_IsolationReport(uint8_t index, RadarDiagnostic *d, uint32_t *seq, uint8_t *mask)
{
    if (iso_stage == 0U || index >= RADAR_COUNT) return 0U;
    *seq = ISO_TAG | iso_stage | (iso_final ? ISO_FINAL : 0U);
    *mask = iso_masks[iso_stage];
    *d = iso_final ? iso_snapshot[index] : Radar_Diagnostic(index);
    if (!iso_final) d->age_ms = iso_outside[index];
    return 1U;
}
#endif
static uint32_t range_limit(uint8_t i)
{
    return i==RADAR_CENTER_INDEX?RADAR_CENTER_FRESH_MS:RADAR_SIDE_FRESH_MS;
}

static void delay_us(uint32_t us)
{
    uint32_t begin = DWT->CYCCNT;
    while ((uint32_t)(DWT->CYCCNT - begin) < us * cycles_per_us) {}
}

void Radar_Init(void)
{
    GPIO_InitTypeDef gpio = {0};
    __HAL_RCC_AFIO_CLK_ENABLE();
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    cycles_per_us = SystemCoreClock / 1000000U;
    phase = 0U;
    next_sensor = 0U;
    radar_enabled = 1U;
#if RADAR_ISOLATION_DIAGNOSTICS
    iso_started = iso_stage = iso_final = 0U;
#endif
    for (uint8_t i = 0; i < RADAR_COUNT; i++) {
        radar_readings[i] = (RadarReading){.distance_cm=RADAR_INVALID, .raw_cm=RADAR_INVALID, .status=2U};
        filters[i] = (RadarFilter){0};
        ttc_reset(i);
        failures[i] = outside_count[i] = 0U;
        range_state[i] = RANGE_UNKNOWN;
        sample_ms[i] = 0U;
        HAL_GPIO_WritePin(pins[i].trig_port, pins[i].trig_pin, GPIO_PIN_RESET);
        gpio.Pin = pins[i].trig_pin;
        gpio.Mode = GPIO_MODE_OUTPUT_PP;
        gpio.Pull = GPIO_NOPULL;
        gpio.Speed = GPIO_SPEED_FREQ_HIGH;
        HAL_GPIO_Init(pins[i].trig_port, &gpio);
        gpio.Pin = pins[i].echo_pin;
        gpio.Mode = GPIO_MODE_IT_RISING_FALLING;
        gpio.Pull = GPIO_NOPULL; /* CENTER 5 V on FT PB7; sides use 3.3 V. */
        HAL_GPIO_Init(pins[i].echo_port, &gpio);
        __HAL_GPIO_EXTI_CLEAR_IT(pins[i].echo_pin);
    }
    /* Capture edges before UART forwarding or motor PWM can delay them. */
    HAL_NVIC_SetPriority(EXTI9_5_IRQn, 0, 0);
    HAL_NVIC_SetPriority(EXTI15_10_IRQn, 0, 0);
    HAL_NVIC_EnableIRQ(EXTI9_5_IRQn);
    HAL_NVIC_EnableIRQ(EXTI15_10_IRQn);
    last_trigger_ms = HAL_GetTick() - RADAR_TRIGGER_PERIOD_MS;
}

void Radar_OnEdge(uint16_t pin)
{
    uint32_t now = DWT->CYCCNT;
    const RadarPin *sensor = &pins[active];
    if (pin != sensor->echo_pin) return;
    GPIO_PinState level = HAL_GPIO_ReadPin(sensor->echo_port, pin);
    if (phase == PHASE_WAIT_RISE && level == GPIO_PIN_SET) {
        if (now-start_cycles >= RADAR_RISE_TIMEOUT_US*cycles_per_us ||
            now-start_cycles >= RADAR_TRANSACTION_US*cycles_per_us) {
            phase = PHASE_LATE_RISE;
        } else {
            rise_cycles = now;
            phase = PHASE_HIGH;
        }
    } else if (phase == PHASE_HIGH && level == GPIO_PIN_RESET) {
        width_cycles = now - rise_cycles;
        phase = (width_cycles >= RADAR_HIGH_TIMEOUT_US*cycles_per_us ||
                 now-start_cycles >= RADAR_TRANSACTION_US*cycles_per_us)
                ? PHASE_LATE_FALL : PHASE_COMPLETE;
    }
}

void HAL_GPIO_EXTI_Callback(uint16_t pin) { Radar_OnEdge(pin); }

static void publish(uint8_t index, uint32_t status, uint32_t echo_us)
{
    if (status == 0U) {
        radar_diag_complete[index]++;
        if (echo_us > radar_diag_max_echo_us[index]) radar_diag_max_echo_us[index] = echo_us;
        radar_diag_high_us[index] = echo_us;
    } else if (status == 3U) {
        radar_diag_no_fall[index]++;
        radar_diag_high_us[index] = (DWT->CYCCNT-rise_cycles)/cycles_per_us;
    }
    uint32_t distance = RADAR_INVALID;
    uint32_t raw = RADAR_INVALID;
    if (status == 0U) {
        raw = (echo_us + 29U) / 58U;
        if (raw < 2U) status = 4U;
        else if (raw > 400U) { status = 5U; raw = RADAR_NO_TARGET; }
    }
    if (status == 2U) diag_no_rise[index]++;
#if RADAR_ISOLATION_DIAGNOSTICS
    if (status == 5U) iso_outside[index]++;
#endif
    uint32_t now = HAL_GetTick();
    /* A confirmation streak cannot span a missing/stale measurement. */
    if (now-sample_ms[index] > range_limit(index)) {
        outside_count[index] = 0U;
        filters[index] = (RadarFilter){0};
        range_state[index] = RANGE_UNKNOWN;
        radar_readings[index].distance_cm = RADAR_INVALID;
    }
    sample_ms[index] = now;
    ttc_sample(index, raw, sample_ms[index], status);
    if (status == 0U) {
        outside_count[index] = 0;
        failures[index] = 0;
        /* Do not mix pre-transition measurements with a reacquired target. */
        if (range_state[index] != RANGE_MEASURED) filters[index] = (RadarFilter){0};
        range_state[index] = RANGE_MEASURED;
        radar_readings[index].valid_samples++;
        RadarFilter *f = &filters[index];
        if (f->used < 3U) { f->values[f->used++] = raw; }
        else { f->values[0] = f->values[1]; f->values[1] = f->values[2]; f->values[2] = raw; }
        if (f->used >= 3U) {
            uint32_t a=f->values[0], b=f->values[1], c=f->values[2], t;
            if(a>b){t=a;a=b;b=t;} if(b>c){t=b;b=c;c=t;} if(a>b){t=a;a=b;b=t;}
            distance=b;
        } else distance=raw;
        radar_readings[index].distance_cm = distance;
        radar_readings[index].last_update_ms = HAL_GetTick();
        radar_readings[index].batches++;
    } else if (status == 5U) {
        /* During a transition retain the nearer of the last raw and
           filtered obstacle readings. Never retain a larger median
           in place of a recently observed nearer obstacle. */
        if (range_state[index] == RANGE_MEASURED &&
            radar_readings[index].raw_cm >= 2U &&
            radar_readings[index].raw_cm <= 400U &&
            radar_readings[index].raw_cm < radar_readings[index].distance_cm) {
            radar_readings[index].distance_cm = radar_readings[index].raw_cm;
        }
        failures[index]=0;
        if (outside_count[index]<RADAR_OUTSIDE_CONFIRM_COUNT) outside_count[index]++;
        range_state[index] = RANGE_PENDING;
        if (outside_count[index]>=RADAR_OUTSIDE_CONFIRM_COUNT) {
            range_state[index] = RANGE_NO_TARGET;
            radar_readings[index].distance_cm=RADAR_NO_TARGET;
            radar_readings[index].last_update_ms=HAL_GetTick();
            filters[index]=(RadarFilter){0};
        }
    } else {
        outside_count[index]=0;
        range_state[index] = RANGE_UNKNOWN;
        radar_readings[index].distance_cm=RADAR_INVALID;
        filters[index]=(RadarFilter){0};
    }
    radar_readings[index].raw_cm = raw;
    radar_readings[index].echo_us = echo_us;
    radar_readings[index].status = status;
    phase = 0U;
}

void Radar_Process(void)
{
    if (!radar_enabled) return;
    uint32_t now_ms = HAL_GetTick();
    uint32_t irq_state = __get_PRIMASK();
    /* Snapshot phase and time together, then consume exactly one result. */
    __disable_irq();
    uint32_t now_cycles = DWT->CYCCNT;
    uint32_t elapsed = now_cycles-start_cycles;
    uint8_t state = phase;
    uint32_t pulse = width_cycles;
    if (state == PHASE_WAIT_RISE &&
        (elapsed >= RADAR_RISE_TIMEOUT_US*cycles_per_us ||
         elapsed >= RADAR_TRANSACTION_US*cycles_per_us))
        state = PHASE_LATE_RISE;
    if (state == PHASE_HIGH &&
        (now_cycles-rise_cycles >= RADAR_HIGH_TIMEOUT_US*cycles_per_us ||
         elapsed >= RADAR_TRANSACTION_US*cycles_per_us))
        state = PHASE_LATE_FALL;
    if (state == PHASE_COMPLETE || state == PHASE_LATE_RISE ||
        state == PHASE_LATE_FALL) {
        phase = PHASE_IDLE;
        __set_PRIMASK(irq_state);
        publish(active, state == PHASE_COMPLETE ? 0U :
                (state == PHASE_LATE_RISE ? 2U : 3U),
                state == PHASE_COMPLETE ? pulse/cycles_per_us : 0U);
    } else {
        __set_PRIMASK(irq_state);
    }
    now_ms = HAL_GetTick();
#if RADAR_ISOLATION_DIAGNOSTICS
    if (!iso_allow_slot(now_ms)) return;
#endif
    if (phase != 0U || (uint32_t)(now_ms - last_trigger_ms) < RADAR_TRIGGER_PERIOD_MS) return;
    active = radar_sequence[next_sensor];
    next_sensor = (next_sensor + 1U) % RADAR_SEQUENCE_COUNT;
    last_trigger_ms = now_ms;
#if RADAR_ISOLATION_DIAGNOSTICS
    /* Consume disabled slots at the same cadence; do not pulse their TRIG. */
    if (!(iso_masks[iso_stage] & (1U << active))) return;
#endif
    radar_readings[active].attempts++;
    const RadarPin *sensor = &pins[active];
    if (HAL_GPIO_ReadPin(sensor->echo_port, sensor->echo_pin) == GPIO_PIN_SET) {
        publish(active, 1U, 0U);
        return;
    }
    HAL_GPIO_WritePin(sensor->trig_port, sensor->trig_pin, GPIO_PIN_RESET);
    delay_us(5U);
    irq_state = __get_PRIMASK();
    __disable_irq();
    __HAL_GPIO_EXTI_CLEAR_IT(sensor->echo_pin);
    /* Recheck after the low setup interval; do not arm on a high line. */
    if (HAL_GPIO_ReadPin(sensor->echo_port, sensor->echo_pin) == GPIO_PIN_SET) {
        __set_PRIMASK(irq_state);
        publish(active, 1U, 0U);
        return;
    }
    phase = PHASE_WAIT_RISE;
    last_trigger_ms = HAL_GetTick();
    start_cycles = DWT->CYCCNT;
    HAL_GPIO_WritePin(sensor->trig_port, sensor->trig_pin, GPIO_PIN_SET);
    delay_us(20U);
    HAL_GPIO_WritePin(sensor->trig_port, sensor->trig_pin, GPIO_PIN_RESET);
    __set_PRIMASK(irq_state);
}

static uint32_t fresh_distance(uint8_t index)
{
    uint32_t limit=range_limit(index);
    uint32_t now=HAL_GetTick();
    uint32_t d=radar_readings[index].distance_cm;
    /* A completed sample is evidence of liveness, not proof of clearance.
       Missing/stale samples and actual measurement errors remain invalid. */
    if (range_state[index]==RANGE_UNKNOWN || now-sample_ms[index]>limit ||
        d==RADAR_INVALID)
        return RADAR_INVALID;
    uint32_t accepted_age = now-radar_readings[index].last_update_ms;
    if (range_state[index]==RANGE_PENDING) {
        /* Bridge only the finite confirmation window: two pending samples
           and the wait for the third. Keep the previous measured obstacle,
           never a previous NO_TARGET, and never renew its timestamp.
           A gap exceeding freshness breaks the streak in publish().
           The absolute bound also prevents indefinite retention. */
        uint32_t cadence = (index==RADAR_CENTER_INDEX ? 2U : 4U)
                           * RADAR_TRIGGER_PERIOD_MS;
        uint32_t pending_limit = 2U*cadence + limit;
        if (d<2U || d>400U || outside_count[index]==0U ||
            outside_count[index]>=RADAR_OUTSIDE_CONFIRM_COUNT ||
            accepted_age>pending_limit)
            return RADAR_INVALID;
        /* Held range is not a new measurement. Reduce the effective
         * clearance by an explicit model-vehicle engineering margin of
         * 1 cm per 10 ms (1 m/s), rounded up. This is NOT a validated
         * bound on an external moving obstacle. Never increase range.
         * Floor at 2 cm so the existing <=12 cm AEB stop still fires. */
        uint32_t reserve_cm = (accepted_age+9U)/10U;
        return d>reserve_cm+2U ? d-reserve_cm : 2U;
    }
    if (accepted_age>limit) return RADAR_INVALID;
    return d;
}

uint32_t Radar_Distance(uint8_t index) { return index < RADAR_COUNT ? fresh_distance(index) : RADAR_INVALID; }

uint32_t Radar_SafetyDistance(void)
{
    uint32_t nearest = RADAR_INVALID;
    for (uint8_t i=0; i<RADAR_COUNT; i++) {
        uint32_t d=fresh_distance(i);
        if (d<nearest) nearest=d;
        if (radar_readings[i].status==0U && (uint32_t)(HAL_GetTick()-sample_ms[i])<=(i==2U?RADAR_CENTER_FRESH_MS:RADAR_SIDE_FRESH_MS) && radar_readings[i].raw_cm<nearest) nearest=radar_readings[i].raw_cm;
    }
    return nearest;
}

uint32_t Radar_FrontDistanceWithMask(uint8_t *invalid_mask)
{
    uint32_t a = fresh_distance(0), b = fresh_distance(1), c = fresh_distance(2);
    uint8_t mask = (a == RADAR_INVALID ? 1U : 0U) |
                   (b == RADAR_INVALID ? 2U : 0U) |
                   (c == RADAR_INVALID ? 4U : 0U);
    if (invalid_mask) *invalid_mask = mask;
    if (mask) return RADAR_INVALID;
    uint32_t nearest = a < b ? a : b;
    nearest = nearest < c ? nearest : c;
    uint32_t safety=Radar_SafetyDistance();
    return safety < nearest ? safety : nearest;
}
uint32_t Radar_FrontDistance(void) { return Radar_FrontDistanceWithMask(0); }

RadarDiagnostic Radar_Diagnostic(uint8_t i)
{
    RadarReading r = radar_readings[i];
    uint32_t tick = HAL_GetTick();
    return (RadarDiagnostic){tick, fresh_distance(i), r.distance_cm, r.raw_cm,
        r.status, r.echo_us, tick-r.last_update_ms, r.attempts, r.valid_samples,
        diag_no_rise[i], radar_diag_no_fall[i]};
}

void Radar_RecordFault(uint8_t invalid_mask)
{
    radar_fault_mask = invalid_mask;
    for (uint8_t i=0; i<RADAR_COUNT; ++i)
        radar_fault_diag[i] = Radar_Diagnostic(i);
    if (++radar_fault_seq == 0U) ++radar_fault_seq;
}
/* No rear sensor installed: never authorize reversing from a front reading. */
uint32_t Radar_RearDistance(void) { return RADAR_INVALID; }

void Radar_SetEnabled(uint8_t enable)
{
    enable = enable ? 1U : 0U;
    if (enable == radar_enabled) return;
    HAL_NVIC_DisableIRQ(EXTI9_5_IRQn);
    HAL_NVIC_DisableIRQ(EXTI15_10_IRQn);
    radar_enabled = enable;
    phase = 0U;
    next_sensor = 0U;
    for (uint8_t i = 0; i < RADAR_COUNT; i++) {
        HAL_GPIO_WritePin(pins[i].trig_port, pins[i].trig_pin, GPIO_PIN_RESET);
        __HAL_GPIO_EXTI_CLEAR_IT(pins[i].echo_pin);
        radar_readings[i].distance_cm = RADAR_INVALID;
        radar_readings[i].status = 2U;
        filters[i] = (RadarFilter){0};
        ttc_reset(i);
        failures[i] = outside_count[i] = 0U;
        range_state[i] = RANGE_UNKNOWN;
        sample_ms[i] = 0U;
    }
    if (enable) {
        last_trigger_ms = HAL_GetTick() - RADAR_TRIGGER_PERIOD_MS;
        HAL_NVIC_EnableIRQ(EXTI9_5_IRQn);
        HAL_NVIC_EnableIRQ(EXTI15_10_IRQn);
    }
}