/* GPIO26 DAC2, continuous DMA. Only this low-priority task waits for DAC. */
#include "voice_manager.h"
#include "voice_assets.h"
#include "driver/dac_continuous.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "nvs.h"
#include <string.h>
static const char *TAG="VOICE";
static portMUX_TYPE lock=portMUX_INITIALIZER_UNLOCKED;
static voice_policy_t policy;
static voice_settings_t stats;
static QueueHandle_t events;
static dac_continuous_handle_t dac;
static bool dirty;
static uint32_t save_after;
static uint32_t now_ms(void){return (uint32_t)(esp_timer_get_time()/1000ULL);}
void voice_event_set(voice_id_t id,bool active,uint32_t ttl) {
 if(!events)return;
 portENTER_CRITICAL(&lock);vp_set(&policy,id,active,now_ms(),ttl);portEXIT_CRITICAL(&lock);
 uint8_t message=(uint8_t)id;xQueueSend(events,&message,0);
}
void voice_settings_get(voice_settings_t *out) {
 portENTER_CRITICAL(&lock);*out=stats;out->enabled=policy.enabled;out->turns=policy.turns;out->adas=policy.adas;out->volume=policy.volume;portEXIT_CRITICAL(&lock);
}
void voice_settings_set(bool enabled,int volume,bool turns,bool adas) {
 if(volume<0||volume>100)return;
 portENTER_CRITICAL(&lock);policy.enabled=enabled;policy.volume=volume;policy.turns=turns;policy.adas=adas;dirty=true;save_after=now_ms()+1000;portEXIT_CRITICAL(&lock);
}
void voice_test(void) {
 /* Explicit test may bypass categories, but never mute, volume or safety priority. */
 voice_event_set(V_BOOT,false,1);voice_event_set(V_BOOT,true,5000);
}
static void persist(void) {
 voice_settings_t s;bool save;
 portENTER_CRITICAL(&lock);save=dirty&&(int32_t)(now_ms()-save_after)>=0;if(save)dirty=false;portEXIT_CRITICAL(&lock);
 if(!save)return;
 voice_settings_get(&s);nvs_handle_t h;
 if(nvs_open("adas_voice",NVS_READWRITE,&h)==ESP_OK) {
  uint32_t bits=s.volume|((uint32_t)s.enabled<<8)|((uint32_t)s.turns<<9)|((uint32_t)s.adas<<10);
  esp_err_t e=nvs_set_u32(h,"settings",bits);if(e==ESP_OK)e=nvs_commit(h);nvs_close(h);
  if(e!=ESP_OK)ESP_LOGW(TAG,"Settings save: %s",esp_err_to_name(e));
 }
}
static void audio_task(void *arg) {
 (void)arg;
 uint8_t chunk[256]; /* ~10.7ms at 24kHz; no whole-clip RAM allocation. */
 for(;;) {
  uint8_t event;
  xQueueReceive(events,&event,pdMS_TO_TICKS(20));while(xQueueReceive(events,&event,0)==pdTRUE){}
  portENTER_CRITICAL(&lock);int pending=vp_next(&policy,now_ms());portEXIT_CRITICAL(&lock);
  if(pending<0)persist();
  portENTER_CRITICAL(&lock);int id=vp_next(&policy,now_ms());if(id>=0)vp_consume(&policy,id);portEXIT_CRITICAL(&lock);
  if(id<0)continue;
  bool cancelled=false,failed=false;
  const voice_asset_t *asset=&voice_assets[id];size_t offset=0;
  while(offset<asset->size) {
   uint8_t volume;bool valid;int urgent;
   portENTER_CRITICAL(&lock);valid=vp_valid(&policy,id,now_ms());urgent=vp_next(&policy,now_ms());volume=policy.volume;portEXIT_CRITICAL(&lock);
   if(!valid||(urgent>=0&&vp_priority(urgent)>vp_priority(id))) {cancelled=true;break;}
   size_t n=asset->size-offset;if(n>sizeof(chunk))n=sizeof(chunk);
   for(size_t i=0;i<n;i++)chunk[i]=(uint8_t)(128+((int)asset->data[offset+i]-128)*volume/100);
   size_t loaded=0;esp_err_t e=dac_continuous_write(dac,chunk,n,&loaded,20);offset+=loaded;
   if(e!=ESP_OK&&e!=ESP_ERR_TIMEOUT) {failed=true;ESP_LOGW(TAG,"DAC write: %s",esp_err_to_name(e));break;}
   vTaskDelay(1); /* UART and LVGL remain on their existing tasks/priorities. */
  }
  if(cancelled||failed) {
   dac_continuous_disable(dac);dac_continuous_enable(dac);
  }
  memset(chunk,128,sizeof(chunk));size_t loaded=0;
  dac_continuous_write(dac,chunk,sizeof(chunk),&loaded,20);
  /* Drain the bounded DMA tail in the audio task only. */
  if(!cancelled)vTaskDelay(pdMS_TO_TICKS(45));
  portENTER_CRITICAL(&lock);if(cancelled)stats.interrupted++;else if(failed)stats.errors++;else stats.played++;portEXIT_CRITICAL(&lock);
 }
}
esp_err_t voice_manager_init(void) {
 vp_init(&policy);nvs_handle_t h;uint32_t bits;
 if(nvs_open("adas_voice",NVS_READONLY,&h)==ESP_OK) {
  if(nvs_get_u32(h,"settings",&bits)==ESP_OK&&(bits&255)<=100) {
   policy.volume=bits&255;policy.enabled=(bits>>8)&1;policy.turns=(bits>>9)&1;policy.adas=(bits>>10)&1;
  }nvs_close(h);
 }
 dac_continuous_config_t cfg={.chan_mask=DAC_CHANNEL_MASK_CH1,.desc_num=4,.buf_size=512,.freq_hz=24000,.offset=0,.clk_src=DAC_DIGI_CLK_SRC_DEFAULT,.chan_mode=DAC_CHANNEL_MODE_SIMUL};
 esp_err_t e=dac_continuous_new_channels(&cfg,&dac);if(e!=ESP_OK)return e;
 e=dac_continuous_enable(dac);if(e!=ESP_OK){dac_continuous_del_channels(dac);dac=NULL;return e;}
 events=xQueueCreate(24,sizeof(uint8_t));
 if(!events||xTaskCreate(audio_task,"adas_voice",4096,NULL,2,NULL)!=pdPASS) {
  if(events) { vQueueDelete(events); }
  events=NULL;dac_continuous_disable(dac);dac_continuous_del_channels(dac);dac=NULL;return ESP_ERR_NO_MEM;
 }
 stats.ready=true;voice_event_set(V_BOOT,true,5000);
 ESP_LOGI(TAG,"Offline HoaiMy: GPIO26 DAC2, U8 mono 24000 Hz, DMA 4x512, task priority 2");
 return ESP_OK;
}
