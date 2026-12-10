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
static bool paired(httpd_req_t *r) {
 char key[65];return httpd_req_get_hdr_value_str(r,"X-ADAS-Key",key,sizeof(key))==ESP_OK&&strcmp(key,GATEWAY_PAIRING_TOKEN)==0;
}
static esp_err_t status(httpd_req_t *r) {
 if(!paired(r))return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Pairing required");
 voice_settings_t s;voice_settings_get(&s);char out[320];
 snprintf(out,sizeof(out),"{\"ok\":true,\"protocol\":1,\"ready\":%s,\"enabled\":%s,\"volume\":%u,\"turns\":%s,\"adas\":%s,\"played\":%lu,\"interrupted\":%lu,\"errors\":%lu}",s.ready?"true":"false",s.enabled?"true":"false",s.volume,s.turns?"true":"false",s.adas?"true":"false",(unsigned long)s.played,(unsigned long)s.interrupted,(unsigned long)s.errors);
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
 if(valid&&strcmp(action->valuestring,"test")==0)voice_test();
 else if(valid&&strcmp(action->valuestring,"settings")==0) {
  const cJSON *e=cJSON_GetObjectItemCaseSensitive(j,"enabled"),*v=cJSON_GetObjectItemCaseSensitive(j,"volume"),*t=cJSON_GetObjectItemCaseSensitive(j,"turns"),*a=cJSON_GetObjectItemCaseSensitive(j,"adas");
  valid=cJSON_IsBool(e)&&integer(v,0,100)&&cJSON_IsBool(t)&&cJSON_IsBool(a);
  if(valid)voice_settings_set(cJSON_IsTrue(e),(int)v->valuedouble,cJSON_IsTrue(t),cJSON_IsTrue(a));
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
