#ifndef L298N_MOTOR_H
#define L298N_MOTOR_H

#include "stm32f1xx_hal.h"

/* Configure GPIO outputs and a PWM channel before calling Init.
 * Remove the ENA/ENB jumper before connecting the PWM signal.
 * Call from the main loop, not an interrupt handler. */
typedef struct {
    GPIO_TypeDef *in1_port;
    uint16_t in1_pin;
    GPIO_TypeDef *in2_port;
    uint16_t in2_pin;
    TIM_HandleTypeDef *pwm;
    uint32_t channel;
    int16_t speed_percent;
    uint8_t ready;
} L298N_Motor;

HAL_StatusTypeDef L298N_Init(L298N_Motor *motor);
/* -100..-1 reverse, 0 coast, 1..100 forward. Reversal pauses 5 ms. */
void L298N_SetSpeed(L298N_Motor *motor, int16_t percent);
void L298N_Stop(L298N_Motor *motor);

#endif
