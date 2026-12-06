
#pragma once

#include <stdbool.h>
#include "esp_err.h"

esp_err_t wifi_https_start(void);

bool wifi_https_ready(void);
