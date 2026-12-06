#pragma once
#include <stdbool.h>
#include "esp_camera.h"
#include "esp_err.h"

#define ADAS_CAMERA_WIDTH 480
#define ADAS_CAMERA_HEIGHT 320
#define ADAS_CAMERA_QUALITY 10

bool camera_capture_init(void);
bool camera_capture_ready(void);
esp_err_t camera_capture_error(void);
// A successful acquisition owns the camera mutex until camera_capture_release().
camera_fb_t *camera_capture_get(void);
void camera_capture_release(camera_fb_t *frame);
