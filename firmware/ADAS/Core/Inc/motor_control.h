#ifndef MOTOR_CONTROL_H
#define MOTOR_CONTROL_H

#include "stm32f1xx_hal.h"

HAL_StatusTypeDef Motor_Init(void);
/* Complete UART line, without CR/LF. Returns 1 for a consumed motor command.
 * ISR only queues the command; GPIO/PWM changes happen in Motor_Process. */
uint8_t Motor_OnLine(const char *line);
void Motor_Process(void);
void Motor_EmergencyStop(void);

/* Điều khiển trực tiếp cho hệ thống ADAS Phanh Khẩn Cấp (AEB) & Tự Né Vật Cản */
void Motor_GetUserPair(int16_t *left, int16_t *right);
void Motor_ResumeUser(void);
extern volatile uint8_t motor_auto_mode;
extern volatile uint8_t motor_aeb_test_state;
extern volatile uint8_t motor_aeb_test_detail; /* 0 none, 1 distance, 2 relative TTC, 3 stationary TTC, 4 fault, 5 STOP, 6 timeout */
extern volatile uint8_t motor_aeb_test_pwm;
/* Controlled AUTO test branch: additive TTC braking only; not calibrated for release. */
#ifndef AEB_TTC_ACTUATION
#define AEB_TTC_ACTUATION 1
#endif
void Motor_SetDirect(int16_t left, int16_t right);
void Motor_SetOverride(uint8_t enable);
uint8_t Motor_GetOverride(void);
int16_t Motor_GetUserTargetSpeed(void);
void Motor_SetUserTargetSpeed(int16_t spd);

extern volatile int16_t motor_left_percent;
extern volatile int16_t motor_right_percent;
extern volatile uint32_t motor_command_count;
extern volatile uint32_t motor_bad_commands;
extern volatile uint8_t motor_timed_out;
extern volatile uint8_t adas_active;
extern volatile uint8_t adas_sensor_guard_enabled;

#endif
