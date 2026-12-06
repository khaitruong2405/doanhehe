#ifndef TOUCH_XPT2046_H
#define TOUCH_XPT2046_H

#include <stdint.h>
#include <stdbool.h>
#include "lvgl.h"

#define TOUCH_MOSI  32
#define TOUCH_MISO  39
#define TOUCH_CLK   25
#define TOUCH_CS    33
#define TOUCH_IRQ   36

#define TOUCH_MIN_X 200
#define TOUCH_MAX_X 3700
#define TOUCH_MIN_Y 240
#define TOUCH_MAX_Y 3800

void touch_xpt2046_init(void);
bool touch_xpt2046_read(int16_t *x, int16_t *y);
void touch_indev_read_cb(lv_indev_t *drv, lv_indev_data_t *data);

#endif // TOUCH_XPT2046_H
