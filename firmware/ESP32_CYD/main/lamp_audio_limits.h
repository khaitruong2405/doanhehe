#pragma once
#include "voice_policy.h"
#define LAMP_AUDIO_VOLUME_MAX 5U
#define AUDIO_DMA_WRITE_WAIT_MS 80
static inline unsigned lamp_audio_volume(unsigned requested,bool lamp) {
    if(requested>100)requested=100;
    return lamp&&requested>LAMP_AUDIO_VOLUME_MAX?LAMP_AUDIO_VOLUME_MAX:requested;
}
static inline bool lamp_audio_keep_ready(const voice_policy_t *p,uint32_t now) {
    /* Keep DC128 during the OFF half of a fresh, active lamp sequence.
     * This does not queue a beep; vp_next still requires the real rising edge. */
    return p->enabled&&p->volume>0&&vp_lamp_fresh(p,now)&&
        (p->lamp_mode=='L'||p->lamp_mode=='R'||p->lamp_mode=='H');
}
