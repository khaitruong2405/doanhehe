#include "motor_control.h"
#include "radar.h"
#include <string.h>

static TIM_HandleTypeDef motor_timer;
static uint8_t motor_initialized = 0;
static volatile uint32_t requested_pair = 0;
static volatile uint32_t requested_sequence = 0;
/* F103_AEB_PWM_22_12 */
static uint32_t applied_sequence = 0;
static volatile uint8_t aeb_enabled = 1U;
/* Explicit-start forward AUTO. Legacy AEBTEST wire names are retained. KEEP never starts or re-arms motion. */
volatile uint8_t motor_aeb_test_state; /* 0 idle, 1 active, 2 AEB, 3 fault, 4 STOP, 5 timeout */
volatile uint8_t motor_aeb_test_detail, motor_aeb_test_pwm;
static volatile uint8_t manual_aeb_latched;
#define AEB_TEST_KEEP_MS 500U
/* Candidate threshold for controlled AUTO experiments, NOT calibrated. */
#define AEB_TTC_STOP_MS 600U

static volatile int16_t user_target_speed = 0;
static volatile uint32_t user_pair, command_ms;
volatile uint8_t motor_auto_mode;
static volatile uint8_t motor_override = 0;
volatile uint8_t adas_active = 0;
/* UART bench test: sensors are intentionally disconnected. */
volatile uint8_t adas_sensor_guard_enabled = 1;

volatile int16_t motor_left_percent = 0;
volatile int16_t motor_right_percent = 0;
volatile uint32_t motor_command_count = 0;
volatile uint32_t motor_bad_commands = 0;
volatile uint8_t motor_timed_out = 0;

/* Ngat Timer 3 chu ky 100 us (10 kHz) de bam xung PWM 100 Hz (100 buoc) cho ca 4 chan:
 * PA0 (IN1), PA1 (IN2), PA4 (IN3), PA5 (IN4)
 * Nho do, 2 jumper ENA va ENB tren bo L298N GIU NGUYEN (cam vao 5V), KHONG CAN RUT JUMPER! */
void TIM3_IRQHandler(void)
{
    if (TIM3->SR & TIM_SR_UIF) {
        TIM3->SR = ~TIM_SR_UIF;
        static uint8_t pwm_count;
        pwm_count = (pwm_count + 1U) % 100U;
        int16_t left = RADAR_ISOLATION_DIAGNOSTICS ? 0 : motor_left_percent;
        int16_t right = RADAR_ISOLATION_DIAGNOSTICS ? 0 : motor_right_percent;
        uint16_t set = 0U;
        if (left > 0 && pwm_count < left) set |= GPIO_PIN_1;
        if (left < 0 && pwm_count < -left) set |= GPIO_PIN_0;
        if (right > 0 && pwm_count < right) set |= GPIO_PIN_5;
        if (right < 0 && pwm_count < -right) set |= GPIO_PIN_4;
        const uint16_t all = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5;
        /* A single BSRR write avoids transient overlap when changing direction. */
        GPIOA->BSRR = (uint32_t)set | ((uint32_t)(all & ~set) << 16U);
    }
}
HAL_StatusTypeDef Motor_Init(void)
{
    GPIO_InitTypeDef gpio = {0};
    uint32_t timer_hz = HAL_RCC_GetPCLK1Freq();

    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_TIM3_CLK_ENABLE();

    /* 4 chan dieu khien IN1, IN2, IN3, IN4 tren GPIOA */
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5, GPIO_PIN_RESET);
    gpio.Pin = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH;
    HAL_GPIO_Init(GPIOA, &gpio);

    if ((RCC->CFGR & RCC_CFGR_PPRE1) != RCC_HCLK_DIV1) timer_hz *= 2U;
    motor_timer.Instance = TIM3;
    motor_timer.Init.Prescaler = (timer_hz / 1000000U) - 1U; // 71 -> 1 MHz counter
    motor_timer.Init.CounterMode = TIM_COUNTERMODE_UP;
    motor_timer.Init.Period = 99U; // 100 us chu ky ngat (10 kHz)
    motor_timer.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    motor_timer.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_Base_Init(&motor_timer) != HAL_OK) return HAL_ERROR;

    /* Bat ngat TIM3 de thuc hien bam xung truc tiep */
    HAL_NVIC_SetPriority(TIM3_IRQn, 3, 0);
    HAL_NVIC_EnableIRQ(TIM3_IRQn);
    if (HAL_TIM_Base_Start_IT(&motor_timer) != HAL_OK) return HAL_ERROR;

    motor_left_percent = 0;
    motor_right_percent = 0;
    motor_initialized = 1U;
    return HAL_OK;
}

static uint8_t parse_percent(const char **cursor, int16_t *value)
{
    const char *p = *cursor;
    int16_t sign = 1;
    uint16_t magnitude = 0U;
    uint8_t digits = 0U;
    if (*p == '-') { sign = -1; p++; }
    else if (*p == '+') p++;
    while (*p >= '0' && *p <= '9') {
        if (++digits > 3U) return 0U;
        magnitude = (uint16_t)(magnitude * 10U + (uint16_t)(*p++ - '0'));
        if (magnitude > 150U) return 0U;
    }
    if (digits == 0U) return 0U;
    *value = (int16_t)(sign * (int16_t)magnitude);
    *cursor = p;
    return 1U;
}

uint8_t Motor_OnLine(const char *line)
{
    /* ACK-compatible consumption, no command can arm or release the lock. */
    if (RADAR_ISOLATION_DIAGNOSTICS) { Motor_EmergencyStop(); return 1U; }
    int16_t left = 0, right = 0;
    uint8_t valid = 0U;
    uint32_t irq_state;
    const char *p;

    if (strcmp(line, "AEBTEST:KEEP") == 0) {
        /* An expired lease cannot be revived by a delayed KEEP, even
           before Motor_Process has observed the timeout. */
        irq_state = __get_PRIMASK();
        __disable_irq();
        uint32_t now = HAL_GetTick();
        if (motor_auto_mode && motor_aeb_test_state == 1U &&
            now-command_ms <= AEB_TEST_KEEP_MS) command_ms = now;
        __set_PRIMASK(irq_state);
        return 1U;
    }
    if (strncmp(line, "AEBTEST:START:", 14U) == 0) {
        p = line + 14U;
        int16_t pwm = 0;
        if (!parse_percent(&p, &pwm) || *p != '\0' || pwm < 20 || pwm > 50 ||
            !motor_auto_mode || !aeb_enabled || !adas_sensor_guard_enabled ||
            motor_aeb_test_state != 0U) return 1U;
        irq_state = __get_PRIMASK();
        __disable_irq();
        left = right = -pwm;
        user_pair = requested_pair = (uint32_t)(uint16_t)left | ((uint32_t)(uint16_t)right << 16U);
        user_target_speed = left;
        command_ms = HAL_GetTick();
        motor_aeb_test_state = 1U;
        motor_aeb_test_detail = 0U;
        motor_aeb_test_pwm = (uint8_t)pwm;
        requested_sequence++;
        __set_PRIMASK(irq_state);
        return 1U;
    }
    if (strcmp(line, "MODE:AUTO") == 0 || strcmp(line, "MODE:MANUAL") == 0) {
        uint8_t next = strcmp(line, "MODE:AUTO") == 0;
        if (next != motor_auto_mode) {
            Motor_EmergencyStop();
            /* Preserve terminal result until the next explicit AUTO transition. */
            if (next) {
                motor_aeb_test_state = 0U;
                motor_aeb_test_detail = motor_aeb_test_pwm = 0U;
            }
        }
        motor_auto_mode = next;
        return 1U;
    }
    if (strcmp(line, "ADAS:ON") == 0 || strcmp(line, "ADAS:OFF") == 0) {
        uint8_t next = strcmp(line, "ADAS:ON") == 0;
        if (next != adas_sensor_guard_enabled) {
            uint8_t was_active = motor_aeb_test_state == 1U;
            Motor_EmergencyStop();
            adas_sensor_guard_enabled = next;
            if (was_active && !next) {motor_aeb_test_state=3U;motor_aeb_test_detail=4U;}
        }
        return 1U;
    }
    if (strcmp(line, "AEB:ON") == 0 || strcmp(line, "AEB:OFF") == 0) {
        irq_state = __get_PRIMASK();
        __disable_irq();
        uint8_t next = strcmp(line, "AEB:ON") == 0;
        if (aeb_enabled != next) {
            aeb_enabled = next;
            requested_sequence++;
            if (!next && motor_auto_mode && motor_aeb_test_state == 1U) {
                Motor_EmergencyStop();
                motor_aeb_test_state = 3U;
                motor_aeb_test_detail = 4U;
            }
        }
        __set_PRIMASK(irq_state);
        return 1U;
    }
    if (strcmp(line, "STOP") == 0 || strcmp(line, "M:STOP") == 0) {
        Motor_EmergencyStop();
        manual_aeb_latched = 0U;
        motor_command_count++;
        return 1U;
    }
    else if (motor_auto_mode) {
        /* Generic M/V/RUN/GO (including old lane commands) have no AUTO authority. */
        if (strcmp(line, "M:0,0") == 0 || strcmp(line, "V:0") == 0) Motor_EmergencyStop();
        return 1U;
    }
    else if (strcmp(line, "RUN") == 0 || strcmp(line, "GO") == 0) {
        user_target_speed = -25;
        left = -25;
        right = -25;
        valid = 1U;
    }
    /* 1. Nhan lenh van toc V:<speed> tu ESP32-CYD */
    else if (strncmp(line, "V:", 2U) == 0) {
        p = line + 2;
        int16_t spd = 0;
        if (parse_percent(&p, &spd) && *p == '\0') {
            user_target_speed = spd;
            if (spd == 0) {
                left = 0;
                right = 0;
                motor_override = 0;
                adas_active = 0;
            } else if (spd > 0) {
                /* spd 1..100: lay truc tiep theo % PWM (1..100) */
                int32_t pct = (spd > 100) ? 100 : spd;
                left = (int16_t)pct;
                right = (int16_t)pct;
            } else {
                /* So lui */
                int32_t pct = (spd < -100) ? -100 : spd;
                left = (int16_t)pct;
                right = (int16_t)pct;
            }
            valid = 1U;
        }
    }
    /* 2. Nhan lenh dieu toc truc tiep 2 banh trai/phai M:<left>,<right> (-100..100) */
    else if (strncmp(line, "M:", 2U) == 0) {
        p = line + 2;
        if (parse_percent(&p, &left) && *p++ == ',' &&
            parse_percent(&p, &right) && *p == '\0') {
            valid = 1U;
        }
    }

    if (!valid) {
        if (strncmp(line, "V:", 2U) != 0 && strncmp(line, "M:", 2U) != 0) return 0U;
        motor_bad_commands++;
        Motor_EmergencyStop();
        return 1U;
    }

    irq_state = __get_PRIMASK();
    __disable_irq();
    user_pair = (uint32_t)(uint16_t)left | ((uint32_t)(uint16_t)right << 16U);
    user_target_speed = (left < 0 || right < 0) ? (left < right ? left : right) : (left > right ? left : right);
    command_ms = HAL_GetTick();
    if (left >= 0 && right >= 0) { motor_override = 0; adas_active = 0; }
    /* Neu he thong ADAS dang thao tac phanh / ne vat can (motor_override == 1),
     * chi cap nhat user_target_speed, KHONG ghi de dong co tru khi la lenh STOP / 0 */
    if (!motor_override || (left == 0 && right == 0)) {
        requested_pair = (uint32_t)(uint16_t)left |
                         ((uint32_t)(uint16_t)right << 16U);
        requested_sequence++;
    }
    motor_command_count++;
    __set_PRIMASK(irq_state);
    return 1U;
}

void Motor_SetDirect(int16_t left, int16_t right)
{
    if (RADAR_ISOLATION_DIAGNOSTICS) { Motor_EmergencyStop(); return; }
    uint32_t irq_state = __get_PRIMASK();
    __disable_irq();
    if (motor_auto_mode) {
        if (!left && !right) Motor_EmergencyStop();
        __set_PRIMASK(irq_state);
        return;
    }
    requested_pair = (uint32_t)(uint16_t)left |
                     ((uint32_t)(uint16_t)right << 16U);
    requested_sequence++;
    __set_PRIMASK(irq_state);
}

void Motor_SetOverride(uint8_t enable)
{
    motor_override = RADAR_ISOLATION_DIAGNOSTICS ? 0U : enable;
}

uint8_t Motor_GetOverride(void)
{
    return motor_override;
}

int16_t Motor_GetUserTargetSpeed(void)
{
    return user_target_speed;
}

void Motor_SetUserTargetSpeed(int16_t spd)
{
    user_target_speed = RADAR_ISOLATION_DIAGNOSTICS ? 0 : spd;
}

void Motor_EmergencyStop(void)
{
    uint32_t irq_state = __get_PRIMASK();
    __disable_irq();
    user_target_speed = 0;
    user_pair = 0;
    if (motor_aeb_test_state == 1U) {
        motor_aeb_test_state = 4U;
        motor_aeb_test_detail = 5U;
    }
    motor_override = 0;
    adas_active = 0;
    requested_pair = 0;
    requested_sequence++;
    motor_left_percent = 0;
    motor_right_percent = 0;
    GPIOA->BRR = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5;
    __set_PRIMASK(irq_state);
}

static int16_t clamp_percent(int16_t value)
{
    return value > 100 ? 100 : (value < -100 ? -100 : value);
}

static void AEB_LimitForwardPwm(uint32_t distance_cm,
                                int16_t *left, int16_t *right)
{
    if (*left >= 0 && *right >= 0) return;
    if (distance_cm <= 12U) {
        *left = 0;
        *right = 0;
        return;
    }
    if (distance_cm >= 22U) return;

    int32_t left_duty = *left < 0 ? -(int32_t)*left : *left;
    int32_t right_duty = *right < 0 ? -(int32_t)*right : *right;
    int32_t peak = left_duty > right_duty ? left_duty : right_duty;
    if (peak <= 28) return;

    int32_t cap = 28 + (peak - 28) * ((int32_t)distance_cm - 13) / 9;
    *left = (int16_t)((int32_t)*left * cap / peak);
    *right = (int16_t)((int32_t)*right * cap / peak);
}

void Motor_Process(void)
{
    uint32_t irq_state, pair, sequence;
    if (!motor_initialized) return;
    if (RADAR_ISOLATION_DIAGNOSTICS) {
        if (requested_pair || user_pair || motor_left_percent || motor_right_percent)
            Motor_EmergencyStop();
        return;
    }
    irq_state = __get_PRIMASK();
    __disable_irq();
    pair = requested_pair;
    sequence = requested_sequence;
    __set_PRIMASK(irq_state);

    /* Read tick and command timestamp together; an ISR KEEP cannot underflow age. */
    irq_state = __get_PRIMASK(); __disable_irq();
    uint32_t now = HAL_GetTick();
    if (motor_auto_mode && motor_aeb_test_state == 1U &&
        (!aeb_enabled || !adas_sensor_guard_enabled ||
         now - command_ms > AEB_TEST_KEEP_MS)) {
        uint8_t reason = (!aeb_enabled || !adas_sensor_guard_enabled) ? 3U : 5U;
        Motor_EmergencyStop(); motor_aeb_test_state = reason;
        motor_aeb_test_detail = reason==3U?4U:6U;
        __set_PRIMASK(irq_state); return;
    }
    if (user_pair && (uint32_t)(now-command_ms)>1000U) {
        Motor_EmergencyStop(); motor_timed_out=1U;
        __set_PRIMASK(irq_state); return;
    }
    __set_PRIMASK(irq_state);
    int16_t left = clamp_percent((int16_t)(pair & 0xFFFFU));
    int16_t right = clamp_percent((int16_t)(pair >> 16U));

    if (motor_auto_mode && motor_aeb_test_state != 1U) left = right = 0;
    if (left < 0 || right < 0) {
        uint8_t reason = 0U, detail = 0U, invalid_mask = 0U;
        if (manual_aeb_latched && !motor_auto_mode) reason = 2U;
        if (motor_auto_mode && (!aeb_enabled || !adas_sensor_guard_enabled)) {reason=3U;detail=4U;}
        if (aeb_enabled && adas_sensor_guard_enabled) {
            if (Radar_FrontDistanceWithMask(&invalid_mask) == RADAR_INVALID) {reason=3U;detail=4U;}
            else {
                uint32_t distance = Radar_SafetyDistance();
                if (distance != RADAR_INVALID && distance != RADAR_NO_TARGET) {
                    AEB_LimitForwardPwm(distance, &left, &right);
                    if (left == 0 && right == 0) {reason=2U;detail=1U;}
                }
#if AEB_TTC_ACTUATION
                /* Additional stop only in explicit-start AUTO. Use the larger
                 * requested forward PWM so slowing does not shrink the TTC envelope. */
                if (motor_auto_mode && !reason) {
                    int16_t rl=(int16_t)(pair & 0xFFFFU), rr=(int16_t)(pair >> 16U);
                    uint16_t pwm=(uint16_t)(rl < rr ? -rl : -rr);
                    const uint8_t i=RADAR_CENTER_INDEX;
                    uint32_t age=now-radar_ttc_shadow[i].sample_ms;
                    uint32_t rel=radar_ttc_shadow[i].ttc_relative_ms;
                    uint32_t stat=Radar_TtcStationaryMs(i,pwm);
                    if (age<=RADAR_CENTER_FRESH_MS) {
                        if (rel!=UINT32_MAX && rel<=AEB_TTC_STOP_MS+age) {reason=2U;detail=2U;}
                        else if (stat!=UINT32_MAX && stat<=AEB_TTC_STOP_MS+age) {reason=2U;detail=3U;}
                    }
                }
#endif
            }
        }
        if (reason) {
            uint32_t irq = __get_PRIMASK(); __disable_irq();
            /* A newer drive command must never postpone a safety stop. */
            Motor_EmergencyStop();
            if (motor_auto_mode) {motor_aeb_test_state=reason;motor_aeb_test_detail=detail;}
            else manual_aeb_latched = 1U;
            __set_PRIMASK(irq);
            /* Motor output is already stopped; never delay braking for diagnostics. */
            if (invalid_mask) Radar_RecordFault(invalid_mask);
            return;
        }
    }
    if (sequence == applied_sequence &&
        left == motor_left_percent && right == motor_right_percent) return;

    if ((left * motor_left_percent < 0) || (right * motor_right_percent < 0)) {
        irq_state = __get_PRIMASK();
        __disable_irq();
        motor_left_percent = motor_right_percent = 0;
        GPIOA->BRR = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5;
        __set_PRIMASK(irq_state);
        HAL_Delay(5U);
    }
    irq_state = __get_PRIMASK();
    __disable_irq();
    /* A STOP/new command received during the reversal delay wins. */
    if (requested_sequence == sequence) {
        applied_sequence = sequence;
        motor_left_percent = left;
        motor_right_percent = right;
        if (left == 0 && right == 0) {
            GPIOA->BRR = GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_4 | GPIO_PIN_5;
        }
        motor_timed_out = 0U;
    }
    __set_PRIMASK(irq_state);
}

void Motor_GetUserPair(int16_t *left, int16_t *right) {
    uint32_t pair=user_pair;
    *left=(int16_t)(pair & 0xffffU); *right=(int16_t)(pair>>16U);
}
void Motor_ResumeUser(void) {
    if (RADAR_ISOLATION_DIAGNOSTICS) { Motor_EmergencyStop(); return; }
    uint32_t irq=__get_PRIMASK(); __disable_irq();
    if (!motor_auto_mode && !manual_aeb_latched) {
        requested_pair=user_pair; requested_sequence++;
    }
    __set_PRIMASK(irq);
}
