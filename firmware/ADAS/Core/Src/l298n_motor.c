#include "l298n_motor.h"

void L298N_Stop(L298N_Motor *motor)
{
    __HAL_TIM_SET_COMPARE(motor->pwm, motor->channel, 0U);
    motor->pwm->Instance->EGR = TIM_EGR_UG;
    HAL_GPIO_WritePin(motor->in1_port, motor->in1_pin, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(motor->in2_port, motor->in2_pin, GPIO_PIN_RESET);
    motor->speed_percent = 0;
}

HAL_StatusTypeDef L298N_Init(L298N_Motor *motor)
{
    HAL_StatusTypeDef result;
    motor->ready = 0U;
    L298N_Stop(motor);
    /* Latch zero duty before enabling the timer output. */
    motor->pwm->Instance->EGR = TIM_EGR_UG;
    result = HAL_TIM_PWM_Start(motor->pwm, motor->channel);
    if (result == HAL_OK) {
        motor->ready = 1U;
    }
    return result;
}

void L298N_SetSpeed(L298N_Motor *motor, int16_t percent)
{
    uint32_t duty;
    uint32_t period;
    if (!motor->ready) {
        return;
    }
    if (percent > 100) percent = 100;
    if (percent < -100) percent = -100;
    if (percent == 0) {
        L298N_Stop(motor);
        return;
    }
    if ((percent > 0 && motor->speed_percent < 0) ||
        (percent < 0 && motor->speed_percent > 0)) {
        L298N_Stop(motor);
        HAL_Delay(5U);
    }

    HAL_GPIO_WritePin(motor->in1_port, motor->in1_pin,
                     percent > 0 ? GPIO_PIN_SET : GPIO_PIN_RESET);
    HAL_GPIO_WritePin(motor->in2_port, motor->in2_pin,
                     percent < 0 ? GPIO_PIN_SET : GPIO_PIN_RESET);

    period = __HAL_TIM_GET_AUTORELOAD(motor->pwm) + 1U;
    duty = (period * (uint32_t)(percent < 0 ? -percent : percent)) / 100U;
    __HAL_TIM_SET_COMPARE(motor->pwm, motor->channel, duty);
    motor->pwm->Instance->EGR = TIM_EGR_UG;
    motor->speed_percent = percent;
}
