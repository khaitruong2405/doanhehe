#pragma once
#include <stdbool.h>
#include "esp_camera.h"
#include "esp_err.h"

esp_err_t camera_capture_profile(bool vga);
bool camera_capture_status(unsigned *width, unsigned *height, unsigned *quality, unsigned *generation);

bool camera_capture_init(void);
bool camera_capture_ready(void);
esp_err_t camera_capture_error(void);
// A successful acquisition owns the camera mutex until camera_capture_release().
camera_fb_t *camera_capture_get(void);
void camera_capture_release(camera_fb_t *frame);

unsigned camera_capture_generation(void);
