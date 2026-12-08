#pragma once
#include <stddef.h>
#include "esp_http_server.h"
esp_err_t gateway_web_register(httpd_handle_t server);
void gateway_web_metadata(char *out, size_t size);

void gateway_web_telemetry_json(char *adas,size_t adas_size,char *speaker,size_t speaker_size);

/* CYD_F103_AEB_ACK_V1 */
void gateway_web_adas_tick(void);
void gateway_web_aeb_ack(bool value);
bool gateway_web_aeb_confirmed(void);
const char *gateway_web_aeb_caption(void);
void gateway_web_request_aeb(bool value);
