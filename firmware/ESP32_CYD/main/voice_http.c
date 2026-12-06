/* Dedicated authenticated voice API. It cannot submit motor commands. */
#include "voice_manager.h"
#include "esp_http_server.h"
#include "gateway_network_config.h"
#include "esp_timer.h"
#include "cJSON.h"
#include <string.h>
#include <math.h>
#include <stdio.h>
static uint32_t last_sequence,last_update;
static char client_id[33];
static char ldw_client[33];
static uint32_t ldw_sequence,ldw_update;
static bool paired(httpd_req_t *r) {
 char key[65];return httpd_req_get_hdr_value_str(r,"X-ADAS-Key",key,sizeof(key))==ESP_OK&&strcmp(key,GATEWAY_PAIRING_TOKEN)==0;
}
static esp_err_t status(httpd_req_t *r) {
 if(!paired(r))return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Pairing required");
 voice_settings_t s;voice_settings_get(&s);char out[896];
 snprintf(out,sizeof(out),"{\"ok\":true,\"protocol\":1,\"ready\":%s,\"enabled\":%s,\"volume\":%u,\"turns\":%s,\"adas\":%s,\"played\":%lu,\"interrupted\":%lu,\"errors\":%lu,\"submitted_samples\":%lu,\"completed_samples\":%lu,\"dma_stops\":%lu,\"dma_underruns\":%lu,\"write_timeouts\":%lu,\"partial_writes\":%lu,\"zero_writes\":%lu,\"drain_timeouts\":%lu,\"tests_completed\":%lu,\"tests_rejected\":%lu,\"test_active\":%s,\"last_event\":%d,\"beep_only\":%s,\"dac_enabled\":%s,\"gpio_low\":%s}",s.ready?"true":"false",s.enabled?"true":"false",s.volume,s.turns?"true":"false",s.adas?"true":"false",(unsigned long)s.played,(unsigned long)s.interrupted,(unsigned long)s.errors,(unsigned long)s.submitted_samples,(unsigned long)s.completed_samples,(unsigned long)s.dma_stops,(unsigned long)s.dma_underruns,(unsigned long)s.write_timeouts,(unsigned long)s.partial_writes,(unsigned long)s.zero_writes,(unsigned long)s.drain_timeouts,(unsigned long)s.tests_completed,(unsigned long)s.tests_rejected,s.test_active?"true":"false",s.last_event,s.beep_only?"true":"false",s.dac_enabled?"true":"false",s.gpio_low?"true":"false");
 httpd_resp_set_type(r,"application/json");httpd_resp_set_hdr(r,"Cache-Control","no-store");return httpd_resp_sendstr(r,out);
}
static bool integer(const cJSON *v,int min,int max) {return cJSON_IsNumber(v)&&isfinite(v->valuedouble)&&v->valuedouble>=min&&v->valuedouble<=max&&floor(v->valuedouble)==v->valuedouble;}
static esp_err_t update(httpd_req_t *r) {
 if(!paired(r))return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Pairing required");
 if(r->content_len<=0||r->content_len>384)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid voice payload");
 char body[385];int received=0;
 while(received<r->content_len) {int n=httpd_req_recv(r,body+received,r->content_len-received);if(n<=0)return ESP_FAIL;received+=n;}body[received]=0;
 cJSON *j=cJSON_Parse(body);if(!j)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Bad JSON");
 const cJSON *protocol=cJSON_GetObjectItemCaseSensitive(j,"protocol");const cJSON *action=cJSON_GetObjectItemCaseSensitive(j,"action");
 bool valid=integer(protocol,1,1)&&cJSON_IsString(action);
 if(valid&&(strcmp(action->valuestring,"test")==0||strcmp(action->valuestring,"test_single")==0||strcmp(action->valuestring,"test_silence")==0||strcmp(action->valuestring,"test_sequence")==0||strcmp(action->valuestring,"test_beep")==0)) {
  voice_test_mode_t mode=VOICE_TEST_BEEP;
  if(strcmp(action->valuestring,"test_silence")==0)mode=VOICE_TEST_SILENCE;
  if(strcmp(action->valuestring,"test_sequence")==0)mode=VOICE_TEST_SEQUENCE;
  if(strcmp(action->valuestring,"test_beep")==0)mode=VOICE_TEST_BEEP;
  if(!voice_test_run(mode)) {cJSON_Delete(j);httpd_resp_set_status(r,"409 Conflict");httpd_resp_set_type(r,"application/json");return httpd_resp_sendstr(r,"{\"ok\":false,\"error\":\"Test busy, muted or DAC unavailable\"}");}
 }
 else if(valid&&strcmp(action->valuestring,"output")==0) {
  const cJSON *b=cJSON_GetObjectItemCaseSensitive(j,"beep_only");valid=cJSON_IsTrue(b);
  if(valid)voice_output_beep_only(cJSON_IsTrue(b));
 } else if(valid&&strcmp(action->valuestring,"settings")==0) {
  const cJSON *e=cJSON_GetObjectItemCaseSensitive(j,"enabled"),*v=cJSON_GetObjectItemCaseSensitive(j,"volume"),*t=cJSON_GetObjectItemCaseSensitive(j,"turns"),*a=cJSON_GetObjectItemCaseSensitive(j,"adas");
  valid=cJSON_IsBool(e)&&integer(v,0,100)&&cJSON_IsBool(t)&&cJSON_IsBool(a);
  if(valid)voice_settings_set(cJSON_IsTrue(e),(int)v->valuedouble,cJSON_IsTrue(t),cJSON_IsTrue(a));
 } else if(valid&&strcmp(action->valuestring,"ldw")==0) {
  const cJSON *s=cJSON_GetObjectItemCaseSensitive(j,"state");
  const cJSON *age=cJSON_GetObjectItemCaseSensitive(j,"observed_age_ms");
  const cJSON *seq=cJSON_GetObjectItemCaseSensitive(j,"sequence");
  const cJSON *client=cJSON_GetObjectItemCaseSensitive(j,"client_id");
  valid=cJSON_IsString(s)&&integer(age,0,320)&&integer(seq,1,2147483647)&&cJSON_IsString(client)&&strlen(client->valuestring)==32;
  if(valid)for(int i=0;i<32;i++)if(!strchr("0123456789abcdef",client->valuestring[i]))valid=false;
  int side=0;
  if(valid) {
   if(!strcmp(s->valuestring,"LEFT"))side=-1;
   else if(!strcmp(s->valuestring,"RIGHT"))side=1;
   else if(strcmp(s->valuestring,"OK")&&strcmp(s->valuestring,"LOST"))valid=false;
  }
  uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
  if(valid&&strcmp(ldw_client,client->valuestring)) {
   if(ldw_client[0]&&(uint32_t)(now-ldw_update)<400U)valid=false;
   else {strcpy(ldw_client,client->valuestring);ldw_sequence=0;}
  }
  if(valid&&(uint32_t)seq->valuedouble<=ldw_sequence)valid=false;
  if(valid) {
   ldw_sequence=(uint32_t)seq->valuedouble;ldw_update=now;
   uint32_t ttl=320U-(uint32_t)age->valuedouble;
   voice_ldw_set(ttl?side:0,ttl);
  }
 } else if(valid&&strcmp(action->valuestring,"observation")==0) {
  const cJSON *on=cJSON_GetObjectItemCaseSensitive(j,"camera_online"),*turn=cJSON_GetObjectItemCaseSensitive(j,"predicted_turn"),*lane=cJSON_GetObjectItemCaseSensitive(j,"lane_known"),*age=cJSON_GetObjectItemCaseSensitive(j,"observed_age_ms"),*seq=cJSON_GetObjectItemCaseSensitive(j,"sequence"),*client=cJSON_GetObjectItemCaseSensitive(j,"client_id");
  valid=cJSON_IsBool(on)&&integer(turn,-1,1)&&cJSON_IsBool(lane)&&integer(age,0,500)&&integer(seq,1,2147483647)&&cJSON_IsString(client)&&strlen(client->valuestring)==32;
  if(valid)for(int i=0;i<32;i++)if(!((client->valuestring[i]>='0'&&client->valuestring[i]<='9')||(client->valuestring[i]>='a'&&client->valuestring[i]<='f')))valid=false;
  if(valid&&(!cJSON_IsTrue(on)||!cJSON_IsTrue(lane))&&turn->valuedouble!=0)valid=false;
  uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
  if(valid) {
   if(strcmp(client_id,client->valuestring)!=0) {
    if(client_id[0]&&(uint32_t)(now-last_update)<3000)valid=false;
    else {strcpy(client_id,client->valuestring);last_sequence=0;}
   }
   if(valid&&(uint32_t)seq->valuedouble<=last_sequence)valid=false;
   if(valid) {last_sequence=(uint32_t)seq->valuedouble;last_update=now;voice_camera_observation(cJSON_IsTrue(on),(int)turn->valuedouble,cJSON_IsTrue(lane));}
  }
 } else valid=false;
 cJSON_Delete(j);
 if(!valid)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid, stale or conflicting voice observation");
 httpd_resp_set_type(r,"application/json");return httpd_resp_sendstr(r,"{\"ok\":true}");
}
esp_err_t voice_http_register(httpd_handle_t server) {
 httpd_uri_t get={.uri="/api/voice",.method=HTTP_GET,.handler=status};
 httpd_uri_t post={.uri="/api/voice",.method=HTTP_POST,.handler=update};
 esp_err_t e=httpd_register_uri_handler(server,&get);if(e!=ESP_OK)return e;
 return httpd_register_uri_handler(server,&post);
}
