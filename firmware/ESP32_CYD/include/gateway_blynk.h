#pragma once
#include "esp_err.h"
#include <stdbool.h>

esp_err_t gateway_blynk_start(void);
bool gateway_blynk_is_connected(void);
