#include "audio_pcm.h"
_Static_assert(AUDIO_BEEP_CYCLE_SAMPLES*AUDIO_BEEP_FREQUENCY_HZ==AUDIO_PCM_RATE,"Beep waveform frequency mismatch");
void audio_pcm_render(audio_pcm_state_t *state,const uint8_t *src,size_t length,
                      size_t offset,unsigned volume,uint8_t *out,size_t count) {
    if(volume>100)volume=100;
    const int32_t target=(int32_t)volume*65536/100;
    const int32_t step=(65536+AUDIO_PCM_FADE-1)/AUDIO_PCM_FADE;
    for(size_t i=0;i<count;i++) {
        if(state->gain_q16<target) {state->gain_q16+=step;if(state->gain_q16>target)state->gain_q16=target;}
        else if(state->gain_q16>target) {state->gain_q16-=step;if(state->gain_q16<target)state->gain_q16=target;}
        size_t pos=offset+i;
        if(pos>=length) {out[i]=AUDIO_PCM_DC;continue;}
        size_t envelope=AUDIO_PCM_FADE;
        if(pos<envelope)envelope=pos;
        if(length-1-pos<envelope)envelope=length-1-pos;
        int32_t centered=(int32_t)src[pos]-AUDIO_PCM_DC;
        /* Signed centered signal only; intermediate multiplication in int64. */
        int32_t sample=AUDIO_PCM_DC+(int32_t)((int64_t)centered*state->gain_q16*(int32_t)envelope/(65536LL*AUDIO_PCM_FADE));
        out[i]=(uint8_t)(sample<0?0:sample>255?255:sample);
    }
}
void audio_pcm_release(uint8_t last,uint8_t *out,size_t count) {
    for(size_t i=0;i<count;i++) {
        size_t remain=i<AUDIO_PCM_FADE?AUDIO_PCM_FADE-1-i:0;
        out[i]=(uint8_t)(AUDIO_PCM_DC+((int32_t)last-AUDIO_PCM_DC)*(int32_t)remain/(int32_t)AUDIO_PCM_FADE);
    }
}
size_t audio_pcm_beep_length(bool urgent) {return urgent?15600U:4320U;}
void audio_pcm_beep(size_t offset,bool urgent,unsigned volume,uint8_t *out,size_t count) {
    /* 800 Hz sine at 24kHz, amplitude limited to +/-24 before user volume.
     * Ordinary: 180ms. Urgent: 3x150ms with 100ms gaps, total650ms. */
    static const int8_t sine[AUDIO_BEEP_CYCLE_SAMPLES]={0,26,52,75,94,110,121,126,126,121,110,94,75,52,26,0,-26,-52,-75,-94,-110,-121,-126,-126,-121,-110,-94,-75,-52,-26};
    if(volume>100)volume=100;
    size_t length=audio_pcm_beep_length(urgent),pulse=urgent?3600U:4320U;
    for(size_t i=0;i<count;i++) {
        size_t pos=offset+i,phase=urgent?pos%6000U:pos;
        if(pos>=length||phase>=pulse) {out[i]=AUDIO_PCM_DC;continue;}
        size_t env=AUDIO_PCM_FADE;
        if(phase<env)env=phase;
        if(pulse-1-phase<env)env=pulse-1-phase;
        int32_t centered=sine[phase%AUDIO_BEEP_CYCLE_SAMPLES];
        out[i]=(uint8_t)(AUDIO_PCM_DC+(int32_t)((int64_t)centered*24*(int32_t)volume*(int32_t)env/(127LL*100*AUDIO_PCM_FADE)));
    }
}
