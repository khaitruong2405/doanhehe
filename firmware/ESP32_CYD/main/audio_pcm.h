#pragma once
#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#define AUDIO_PCM_RATE 24000U
#define AUDIO_PCM_DC 128
#define AUDIO_PCM_FADE 600U /* 25 ms */
typedef struct { int32_t gain_q16; } audio_pcm_state_t;
void audio_pcm_render(audio_pcm_state_t *state, const uint8_t *src, size_t length,
                      size_t offset, unsigned volume, uint8_t *out, size_t count);
void audio_pcm_release(uint8_t last, uint8_t *out, size_t count);
size_t audio_pcm_beep_length(bool urgent);
void audio_pcm_beep(size_t offset,bool urgent,unsigned volume,uint8_t *out,size_t count);

#define AUDIO_BEEP_FREQUENCY_HZ 800U
#define AUDIO_BEEP_CYCLE_SAMPLES 30U
