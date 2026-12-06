#pragma once
#include "esp_err.h"

/* Start authenticated Wi-Fi configuration service once, after Wi-Fi init. */
esp_err_t gateway_https_start(void);
