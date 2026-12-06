/* Offline U8 PCM -> GPIO26 DAC2. This module never writes actuator commands. */
#include "voice_manager.h"
#include "audio_pcm.h"
#include "lamp_audio_limits.h"
#include "driver/dac_continuous.h"
#include "driver/gpio.h"
#include "driver/rtc_io.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "nvs.h"
#include <string.h>
#include <stdio.h>
#if !CONFIG_DAC_DMA_AUTO_16BIT_ALIGN
#error "Voice source is U8: CONFIG_DAC_DMA_AUTO_16BIT_ALIGN must be enabled"
#endif
#define BLOCK 1024U
#define DMA_DESCRIPTORS 6U
#define DMA_BYTES 1024U /* Physical 16-bit slots: total ring = 3072 U8 samples, 128ms. */
#define IO_DEADLINE_MS 250U
_Static_assert(AUDIO_DMA_WRITE_WAIT_MS*2U*AUDIO_PCM_RATE>DMA_BYTES*1000U,"DAC wait must exceed one full descriptor period");
static const char *TAG="VOICE";
static portMUX_TYPE lock=portMUX_INITIALIZER_UNLOCKED;
static voice_policy_t policy;
static voice_settings_t stats;
static QueueHandle_t tests;
static TaskHandle_t worker;
static dac_continuous_handle_t dac;
static bool dirty,feeding,expected_stop=true,test_reserved,beep_only,output_enabled;
static uint32_t save_after;
static int ldw_side;
static uint32_t ldw_expires,ldw_received;
static bool ldw_gate;
static uint32_t lamp_stm_tick;
static uint8_t last_sample=AUDIO_PCM_DC;
static uint32_t now_ms(void) {return (uint32_t)(esp_timer_get_time()/1000ULL);}

static bool IRAM_ATTR converted(dac_continuous_handle_t handle,const dac_event_data_t *e,void *ctx) {
    (void)handle;(void)ctx;BaseType_t wake=pdFALSE;
    portENTER_CRITICAL_ISR(&lock);
    stats.completed_samples+=(uint32_t)(e->write_bytes/2U);
    portEXIT_CRITICAL_ISR(&lock);
    if(worker)vTaskNotifyGiveFromISR(worker,&wake);
    return wake==pdTRUE;
}
static bool IRAM_ATTR stopped(dac_continuous_handle_t handle,const dac_event_data_t *e,void *ctx) {
    (void)handle;(void)e;(void)ctx;BaseType_t wake=pdFALSE;
    portENTER_CRITICAL_ISR(&lock);
    stats.dma_stops++;
    if(feeding&&!expected_stop)stats.dma_underruns++;
    portEXIT_CRITICAL_ISR(&lock);
    if(worker)vTaskNotifyGiveFromISR(worker,&wake);
    return wake==pdTRUE;
}
/* Small bounded parser for the UART RX task. No scanf or allocation. */
static bool lamp_u32(const char **p,uint32_t *out,char end) {
    const char *s=*p;uint32_t value=0;
    if(*s<'0'||*s>'9')return false;
    do {
        uint32_t d=(uint32_t)(*s-'0');
        if(value>(UINT32_MAX-d)/10U)return false;
        value=value*10U+d;++s;
    }while(*s>='0'&&*s<='9');
    if(*s!=end)return false;
    *out=value;*p=end?s+1:s;return true;
}
static bool lamp_parse(const char *line,uint32_t *seq,uint32_t *tick,char *mode,uint32_t *mask,uint32_t *rising) {
    if(strncmp(line,"LAMP:",5)!=0)return false;
    const char *p=line+5;
    if(!lamp_u32(&p,seq,',')||!lamp_u32(&p,tick,','))return false;
    if(!*p||!strchr("OLRH",*p)||p[1]!=',')return false;
    *mode=*p;p+=2;
    if(!lamp_u32(&p,mask,',')||!lamp_u32(&p,rising,'\0'))return false;
    uint32_t expected=*mode=='L'?1U:*mode=='R'?2U:*mode=='H'?3U:0U;
    return (*mask==0||*mask==expected)&&*rising<=1U&&(!*rising||*mask);
}
bool voice_lamp_line(const char *line) {
    if(strncmp(line,"LAMP:",5)!=0)return false;
    uint32_t seq,stm_tick,mask,rising;char mode;
    if(!lamp_parse(line,&seq,&stm_tick,&mode,&mask,&rising))return true;
    portENTER_CRITICAL(&lock);
    uint32_t before=policy.lamp_seq;
    bool seen=policy.lamp_seen, fresh=vp_lamp_fresh(&policy,now_ms());
    char old_mode=policy.lamp_mode;
    uint8_t old_mask=policy.lamp_mask;
    bool old_pending=policy.lamp_pending;
    vp_lamp(&policy,now_ms(),seq,mode,(uint8_t)mask,rising!=0);
    bool accepted=!seen||policy.lamp_seq!=before;
    if(rising&&policy.lamp_pending&&accepted)lamp_stm_tick=stm_tick;
    bool changed=accepted&&(!fresh||old_mode!=policy.lamp_mode||old_mask!=policy.lamp_mask||old_pending!=policy.lamp_pending||rising);
    portEXIT_CRITICAL(&lock);
    if(changed&&worker)xTaskNotifyGive(worker);
    return true;
}
bool voice_lamp_snapshot(char *mode,uint8_t *mask) {
    portENTER_CRITICAL(&lock);
    bool valid=vp_lamp_fresh(&policy,now_ms());
    *mode=valid?policy.lamp_mode:'O';*mask=valid?policy.lamp_mask:0;
    portEXIT_CRITICAL(&lock);
    return valid;
}
void voice_event_set(voice_id_t id,bool active,uint32_t ttl) {
    if(!voice_warning_event(id))return;
    portENTER_CRITICAL(&lock);
    bool before=policy.slots[id].active,before_clear=policy.slots[id].clearing;
    vp_set(&policy,id,active,now_ms(),ttl);
    bool changed=before!=policy.slots[id].active||before_clear!=policy.slots[id].clearing;
    portEXIT_CRITICAL(&lock);
    /* State is authoritative. No 160 event messages/s filling a test queue. */
    if(changed&&worker)xTaskNotifyGive(worker);
}
/* All setters share the existing audio owner lock. No motor or GPIO writes here. */
static void ldw_apply_locked(uint32_t now) {
    int side=ldw_gate&&(int32_t)(now-ldw_expires)<0?ldw_side:0;
    uint32_t ttl=side?(uint32_t)(ldw_expires-now):0;
    vp_set(&policy,V_LDW_LEFT,side==-1,now,ttl);
    vp_set(&policy,V_LDW_RIGHT,side==1,now,ttl);
}
void voice_ldw_set(int side,uint32_t ttl_ms) {
    if(side < -1 || side > 1)return;
    portENTER_CRITICAL(&lock);
    uint32_t now=now_ms();
    if(side!=ldw_side || (int32_t)(now-ldw_expires)>=0)ldw_received=now;
    ldw_side=side;ldw_expires=now+(ttl_ms>320U?320U:ttl_ms);
    ldw_apply_locked(now);
    portEXIT_CRITICAL(&lock);
    if(worker)xTaskNotifyGive(worker);
}
int voice_ldw_side(void) {
    portENTER_CRITICAL(&lock);
    int side=(int32_t)(now_ms()-ldw_expires)<0?ldw_side:0;
    portEXIT_CRITICAL(&lock);return side;
}
void voice_ldw_gate(bool enabled) {
    portENTER_CRITICAL(&lock);
    bool changed=ldw_gate!=enabled;ldw_gate=enabled;
    if(changed)ldw_apply_locked(now_ms());
    portEXIT_CRITICAL(&lock);
    if(changed&&worker)xTaskNotifyGive(worker);
}
void voice_speaker_set_enabled(bool enabled) {
    portENTER_CRITICAL(&lock);
    if(policy.enabled!=enabled){
        policy.enabled=enabled;policy.lamp_pending=false;dirty=true;save_after=now_ms()+1000;
        /* Do not replay expired events. Current LDW is eligible again. */
        if(enabled)ldw_apply_locked(now_ms());
    }
    portEXIT_CRITICAL(&lock);
    if(worker)xTaskNotifyGive(worker);
}
void voice_settings_get(voice_settings_t *out) {
    portENTER_CRITICAL(&lock);*out=stats;
    out->beep_only=beep_only;out->enabled=policy.enabled;out->turns=policy.turns;out->adas=policy.adas;out->volume=policy.volume;
    portEXIT_CRITICAL(&lock);
}
void voice_settings_set(bool enabled,int volume,bool turns,bool adas) {
    if(volume<0||volume>100)return;
    portENTER_CRITICAL(&lock);
    policy.enabled=enabled;policy.lamp_pending=false;policy.volume=volume;policy.turns=false;policy.adas=adas;
    (void)turns;
    dirty=true;save_after=now_ms()+1000;
    portEXIT_CRITICAL(&lock);
    if(worker)xTaskNotifyGive(worker);
}
bool voice_test_run(voice_test_mode_t mode) {
    if((mode!=VOICE_TEST_SILENCE&&mode!=VOICE_TEST_BEEP)||!tests)return false;
    portENTER_CRITICAL(&lock);
    bool accept=stats.ready&&!test_reserved&&(mode==VOICE_TEST_SILENCE||(policy.enabled&&policy.volume>0));
    if(accept)test_reserved=true;else stats.tests_rejected++;
    portEXIT_CRITICAL(&lock);
    if(!accept)return false;
    if(xQueueSend(tests,&mode,0)!=pdTRUE) {
        portENTER_CRITICAL(&lock);test_reserved=false;stats.tests_rejected++;portEXIT_CRITICAL(&lock);return false;
    }
    if(worker)xTaskNotifyGive(worker);
    return true;
}
void voice_output_beep_only(bool enabled) {(void)enabled; /* Warning beeps only, no speech backend. */}
void voice_test(void) {if(!voice_test_run(VOICE_TEST_BEEP))ESP_LOGW(TAG,"Beep test unavailable/busy");}
static void persist(void) {
    voice_settings_t s;bool save;
    portENTER_CRITICAL(&lock);save=dirty&&(int32_t)(now_ms()-save_after)>=0;if(save)dirty=false;portEXIT_CRITICAL(&lock);
    if(!save)return;
    voice_settings_get(&s);nvs_handle_t h;
    esp_err_t e=nvs_open("adas_beep",NVS_READWRITE,&h);
    if(e==ESP_OK) {
        uint32_t bits=s.volume|((uint32_t)s.enabled<<8)|((uint32_t)s.turns<<9)|((uint32_t)s.adas<<10)|((uint32_t)s.beep_only<<11);
        e=nvs_set_u32(h,"settings",bits);if(e==ESP_OK)e=nvs_commit(h);nvs_close(h);
    }
    if(e!=ESP_OK) {
        portENTER_CRITICAL(&lock);dirty=true;save_after=now_ms()+3000;portEXIT_CRITICAL(&lock);
        ESP_LOGW(TAG,"Settings persistence: %s",esp_err_to_name(e));
    }
}
/* Always submit full even blocks. Driver performs the only U8 -> 16-bit expansion.
 * A timeout can already have loaded data: advance by the returned count only. */
static esp_err_t write_block(uint8_t data[BLOCK]) {
    size_t offset=0;uint32_t start=now_ms();
    while(offset<BLOCK) {
        size_t loaded=0,remaining=BLOCK-offset;
        esp_err_t e=dac_continuous_write(dac,data+offset,remaining,&loaded,AUDIO_DMA_WRITE_WAIT_MS);
        if(loaded>remaining)return ESP_ERR_INVALID_SIZE;
        portENTER_CRITICAL(&lock);
        stats.submitted_samples+=(uint32_t)loaded;
        if(loaded<remaining)stats.partial_writes++;
        if(!loaded)stats.zero_writes++;
        if(e==ESP_ERR_TIMEOUT)stats.write_timeouts++;
        portEXIT_CRITICAL(&lock);
        if(loaded) {offset+=loaded;last_sample=data[offset-1];}
        if(e!=ESP_OK&&e!=ESP_ERR_TIMEOUT)return e;
        if(offset==BLOCK)return ESP_OK;
        if((uint32_t)(now_ms()-start)>=IO_DEADLINE_MS)return ESP_ERR_TIMEOUT;
        if(!loaded)vTaskDelay(1);
    }
    return ESP_OK;
}
static bool drain(void) {
    uint32_t target,start=now_ms();
    portENTER_CRITICAL(&lock);expected_stop=true;feeding=false;target=stats.submitted_samples;portEXIT_CRITICAL(&lock);
    for(;;) {
        portENTER_CRITICAL(&lock);uint32_t done=stats.completed_samples;portEXIT_CRITICAL(&lock);
        if((int32_t)(done-target)>=0)return true;
        if((uint32_t)(now_ms()-start)>=IO_DEADLINE_MS) {
            portENTER_CRITICAL(&lock);stats.drain_timeouts++;portEXIT_CRITICAL(&lock);return false;
        }
        ulTaskNotifyTake(pdTRUE,pdMS_TO_TICKS(10));
    }
}
static void audio_fault(esp_err_t e) {
    /* One bounded attempt to park at DC128; never reset/enable DAC in a loop. */
    uint8_t silence[BLOCK];memset(silence,AUDIO_PCM_DC,sizeof(silence));
    portENTER_CRITICAL(&lock);expected_stop=true;feeding=false;stats.errors++;stats.ready=false;portEXIT_CRITICAL(&lock);
    (void)write_block(silence);(void)drain();
    ESP_LOGE(TAG,"Audio parked, no automatic DAC restart: %s",esp_err_to_name(e));
}
static bool urgent_for_test(void) {
    portENTER_CRITICAL(&lock);int id=vp_next(&policy,now_ms());portEXIT_CRITICAL(&lock);
    return id>=0&&vp_priority(id)>=60;
}
typedef enum {PLAY_OK,PLAY_CANCELLED,PLAY_FAILED} play_result_t;
static play_result_t play_beep(int id,bool test) {
    uint8_t chunk[BLOCK];bool is_ldw=id==V_LDW_LEFT||id==V_LDW_RIGHT;
    bool is_lamp=!test&&vp_lamp_event(id);
    bool urgent_pattern=!test&&!is_ldw&&!is_lamp&&vp_priority(id)>=80,cancelled=false;
    size_t length=is_lamp?2U*BLOCK:audio_pcm_beep_length(urgent_pattern);
    portENTER_CRITICAL(&lock);stats.last_event=id;feeding=true;expected_stop=false;portEXIT_CRITICAL(&lock);
    ESP_LOGI(TAG,"Start %s beep event=%d",test?"TEST":"alert",id);
    for(size_t offset=0;offset<length;offset+=BLOCK) {
        portENTER_CRITICAL(&lock);
        int urgent=vp_next(&policy,now_ms());unsigned volume=lamp_audio_volume(policy.volume,is_lamp);
        bool allowed=policy.enabled&&volume>0&&(test||vp_valid(&policy,id,now_ms()));
        if(is_ldw&&(vp_valid(&policy,V_AEB,now_ms())||vp_valid(&policy,V_FCW,now_ms())))allowed=false;
        if(is_lamp && offset==0 && (uint32_t)(now_ms()-policy.lamp_edge_rx)>120U)allowed=false;
        portEXIT_CRITICAL(&lock);
        if(!allowed||(urgent>=0&&(test?vp_priority(urgent)>=60:vp_priority(urgent)>vp_priority(id)))) {cancelled=true;break;}
        if(is_lamp&&offset!=0)audio_pcm_release(last_sample,chunk,BLOCK);
        else audio_pcm_beep(offset,urgent_pattern,volume,chunk,BLOCK);
        if(is_lamp&&offset==0){
            portENTER_CRITICAL(&lock);uint32_t received=policy.lamp_edge_rx,stm_tick=lamp_stm_tick;portEXIT_CRITICAL(&lock);
            ESP_LOGI(TAG,"LAMP_PCM_SUBMIT event=%d stm_tick=%lu rx_ms=%lu submit_ms=%lu",id,(unsigned long)stm_tick,(unsigned long)received,(unsigned long)now_ms());
        }
        if(is_ldw&&offset==0){
            portENTER_CRITICAL(&lock);uint32_t received=ldw_received;portEXIT_CRITICAL(&lock);
            ESP_LOGI(TAG,"LDW_PCM_SUBMIT rx_ms=%lu submit_ms=%lu",(unsigned long)received,(unsigned long)now_ms());
        }
        if(offset+BLOCK>=length) {portENTER_CRITICAL(&lock);expected_stop=true;portEXIT_CRITICAL(&lock);}
        esp_err_t e=write_block(chunk);if(e!=ESP_OK) {audio_fault(e);return PLAY_FAILED;}
    }
    if(cancelled) {
        audio_pcm_release(last_sample,chunk,BLOCK);
        portENTER_CRITICAL(&lock);expected_stop=true;portEXIT_CRITICAL(&lock);
        esp_err_t e=write_block(chunk);if(e!=ESP_OK) {audio_fault(e);return PLAY_FAILED;}
    }
    if(!drain()) {audio_fault(ESP_ERR_TIMEOUT);return PLAY_FAILED;}
    portENTER_CRITICAL(&lock);if(cancelled)stats.interrupted++;else stats.played++;portEXIT_CRITICAL(&lock);
    return cancelled?PLAY_CANCELLED:PLAY_OK;
}
static void run_test(voice_test_mode_t mode) {
    portENTER_CRITICAL(&lock);stats.test_active=true;portEXIT_CRITICAL(&lock);
    bool complete=true;
    if(mode==VOICE_TEST_SILENCE) {
        uint8_t silence[BLOCK];memset(silence,AUDIO_PCM_DC,sizeof(silence));
        portENTER_CRITICAL(&lock);feeding=true;expected_stop=false;portEXIT_CRITICAL(&lock);
        for(unsigned i=0;i<47;i++) {
            if(urgent_for_test()) {complete=false;break;}
            if(i==46) {portENTER_CRITICAL(&lock);expected_stop=true;portEXIT_CRITICAL(&lock);}
            esp_err_t e=write_block(silence);if(e!=ESP_OK) {audio_fault(e);complete=false;break;}
        }
        if(!drain()) {audio_fault(ESP_ERR_TIMEOUT);complete=false;}
    } else complete=play_beep(V_BOOT,true)==PLAY_OK;
    portENTER_CRITICAL(&lock);stats.test_active=false;test_reserved=false;if(complete)stats.tests_completed++;portEXIT_CRITICAL(&lock);
}
/* Only the audio worker owns the DAC/GPIO transition. No effect on UART/PWM. */
static esp_err_t output_power(bool on) {
    uint8_t ramp[BLOCK];esp_err_t e;
    if(on==output_enabled)return ESP_OK;
    portENTER_CRITICAL(&lock);expected_stop=true;feeding=false;portEXIT_CRITICAL(&lock);
    if(on) {
        e=dac_continuous_enable(dac);if(e!=ESP_OK)return e;
        output_enabled=true;
        portENTER_CRITICAL(&lock);stats.dac_enabled=true;stats.gpio_low=false;portEXIT_CRITICAL(&lock);
        for(unsigned i=0;i<BLOCK;i++)ramp[i]=i<AUDIO_PCM_FADE?(uint8_t)(AUDIO_PCM_DC*i/(AUDIO_PCM_FADE-1)):AUDIO_PCM_DC;
        e=write_block(ramp);if(e!=ESP_OK)return e;
        if(!drain())return ESP_ERR_TIMEOUT;
        portENTER_CRITICAL(&lock);stats.dac_enabled=true;stats.gpio_low=false;portEXIT_CRITICAL(&lock);
        ESP_LOGI(TAG,"DAC ON, ramp0->128 complete");
    } else {
        /* This is a power-down voltage ramp, not unsigned PCM silence. */
        uint8_t from=last_sample;
        for(unsigned i=0;i<BLOCK;i++)ramp[i]=i<AUDIO_PCM_FADE?(uint8_t)((unsigned)from*(AUDIO_PCM_FADE-1-i)/(AUDIO_PCM_FADE-1)):0;
        e=write_block(ramp);
        bool drained=e==ESP_OK&&drain();
        if(!drained)ESP_LOGW(TAG,"Mute ramp/drain failed; forcing DAC power down");
        e=dac_continuous_disable(dac);if(e!=ESP_OK)return e;
        output_enabled=false;
        portENTER_CRITICAL(&lock);stats.dac_enabled=false;stats.gpio_low=false;portEXIT_CRITICAL(&lock);
        /* Preload the digital latch before releasing RTC/DAC routing. */
        e=gpio_set_level(GPIO_NUM_26,0);if(e!=ESP_OK)return e;
        e=gpio_set_direction(GPIO_NUM_26,GPIO_MODE_OUTPUT);if(e!=ESP_OK)return e;
        e=rtc_gpio_deinit(GPIO_NUM_26);if(e!=ESP_OK)return e;
        portENTER_CRITICAL(&lock);stats.dac_enabled=false;stats.gpio_low=true;portEXIT_CRITICAL(&lock);
        ESP_LOGI(TAG,"HARD MUTE: DAC OFF, GPIO26 output LOW");
    }
    return ESP_OK;
}
static void audio_task(void *arg) {
    (void)arg;
    /* Start with the physical output clamped LOW, even when saved settings mute. */
    esp_err_t e=gpio_set_level(GPIO_NUM_26,0);
    if(e==ESP_OK)e=gpio_set_direction(GPIO_NUM_26,GPIO_MODE_OUTPUT);
    if(e==ESP_OK)e=rtc_gpio_deinit(GPIO_NUM_26);
    portENTER_CRITICAL(&lock);stats.ready=e==ESP_OK;stats.gpio_low=e==ESP_OK;portEXIT_CRITICAL(&lock);
    if(e!=ESP_OK)ESP_LOGE(TAG,"Audio GPIO init: %s",esp_err_to_name(e));
    for(;;) {
        persist();
        portENTER_CRITICAL(&lock);bool ready=stats.ready;int pending=ready?vp_next(&policy,now_ms()):-1;bool want=pending>=0||lamp_audio_keep_ready(&policy,now_ms());portEXIT_CRITICAL(&lock);
        voice_test_mode_t mode;bool has_test=ready&&xQueueReceive(tests,&mode,0)==pdTRUE;
        if(ready) {
            e=output_power(want||has_test);
            if(e!=ESP_OK) {
                audio_fault(e);
                portENTER_CRITICAL(&lock);if(has_test){test_reserved=false;stats.tests_rejected++;}portEXIT_CRITICAL(&lock);
                continue;
            }
        }
        portENTER_CRITICAL(&lock);int id=ready&&want?vp_next(&policy,now_ms()):-1;if(id>=0)vp_consume_at(&policy,id,now_ms());portEXIT_CRITICAL(&lock);
        if(id>=0) {
            /* Preserve a dequeued diagnostic until after a higher-priority event. */
            if(has_test)xQueueSendToFront(tests,&mode,0);
            (void)play_beep(id,false);
            continue;
        }
        if(has_test) {run_test(mode);continue;}
        persist();ulTaskNotifyTake(pdTRUE,pdMS_TO_TICKS(20));
    }
}
esp_err_t voice_manager_init(void) {
    /* Onboard DAC/speaker disabled to save RAM/CPU/power; audio handled on laptop. */
    vp_init(&policy);policy.enabled=false;policy.volume=0;policy.turns=false;beep_only=true;stats.last_event=-1;
    stats.ready=false;
    ESP_LOGI(TAG,"CYD onboard speaker disabled (laptop voice mode)");
    return ESP_OK;
}
#if 0
static esp_err_t voice_manager_init_disabled(void) {
    if(dac||worker)return ESP_ERR_INVALID_STATE;
    vp_init(&policy);policy.volume=10;policy.turns=false;beep_only=true;stats.last_event=-1;nvs_handle_t h;uint32_t bits;
    if(nvs_open("adas_beep",NVS_READONLY,&h)==ESP_OK) {
        if(nvs_get_u32(h,"settings",&bits)==ESP_OK&&(bits&255)<=100) {
            policy.volume=bits&255;policy.enabled=(bits>>8)&1;policy.turns=false;policy.adas=(bits>>10)&1;beep_only=true;
        }
        nvs_close(h);
    }
    tests=xQueueCreate(1,sizeof(voice_test_mode_t));if(!tests)return ESP_ERR_NO_MEM;
    dac_continuous_config_t cfg={.chan_mask=DAC_CHANNEL_MASK_CH1,.desc_num=DMA_DESCRIPTORS,.buf_size=DMA_BYTES,.freq_hz=AUDIO_PCM_RATE,.offset=0,.clk_src=DAC_DIGI_CLK_SRC_DEFAULT,.chan_mode=DAC_CHANNEL_MODE_SIMUL};
    esp_err_t e=dac_continuous_new_channels(&cfg,&dac);if(e!=ESP_OK)goto fail;
    dac_event_callbacks_t callbacks={.on_convert_done=converted,.on_stop=stopped};
    e=dac_continuous_register_event_callback(dac,&callbacks,NULL);if(e!=ESP_OK)goto fail_dac;
    if(xTaskCreate(audio_task,"adas_voice",6144,NULL,2,&worker)!=pdPASS) {e=ESP_ERR_NO_MEM;goto fail_dac;}
    ESP_LOGI(TAG,"U8 mono24k, auto16 align, GPIO26 DAC2, DMA6x1024, fade25ms, lamp volume<=10%, wait80ms, DAC warm during lamp sequence");
    return ESP_OK;
fail_dac:
    dac_continuous_del_channels(dac);dac=NULL;
fail:
    vQueueDelete(tests);tests=NULL;return e;
}
#endif
