#pragma once
#include "esp_err.h"
#include <stddef.h>

esp_err_t gateway_uart_start(void);
int gateway_uart_send(const char *cmd);


#include <stdint.h>
int gateway_uart_send_auto(int left,int right,uint32_t epoch);
