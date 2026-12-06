#pragma once
#include <stddef.h>
#include "esp_http_server.h"
esp_err_t gateway_web_register(httpd_handle_t server);
void gateway_web_metadata(char *out, size_t size);

void gateway_web_telemetry_json(char *adas,size_t adas_size,char *speaker,size_t speaker_size);
