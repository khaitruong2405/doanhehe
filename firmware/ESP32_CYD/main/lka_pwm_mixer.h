#ifndef LKA_PWM_MIXER_H
#define LKA_PWM_MIXER_H
/* Forward PWM is negative. Positive trim preserves legacy CYD right-steer channel ordering.
 * L/R are firmware channels; do not infer physical wheel mapping from names.
 * User PWM is the mean/base during LKA, not the per-wheel ceiling.
 * Preserve the mean at saturation; never reverse a wheel or exceed 100%.
 * This is open-loop PWM mixing, not a measured velocity controller. */
static inline void assist_mix_forward(int speed, int trim, int *left, int *right)
{
    if (speed < 0) speed = 0;
    if (speed > 100) speed = 100;
    int limit = speed < 100-speed ? speed : 100-speed;
    if (limit > 15) limit = 15;
    if (trim > limit) trim = limit;
    if (trim < -limit) trim = -limit;
    *left = -(speed - trim);
    *right = -(speed + trim);
}
#endif
