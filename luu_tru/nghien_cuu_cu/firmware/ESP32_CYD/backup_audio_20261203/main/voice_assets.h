#pragma once
#include <stddef.h>
#include <stdint.h>
#include "voice_policy.h"
typedef struct { const uint8_t *data; size_t size; } voice_asset_t;
extern const voice_asset_t voice_assets[V_COUNT];
