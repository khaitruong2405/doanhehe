/* Phone web integration only. No motor mixer, watchdog or MCU changes. */
#include "gateway_web.h"
#include "voice_manager.h"
#include "gateway_state.h"
#include "gateway_uart.h"
#include "gateway_http.h"
#include "gateway_network_config.h"
#include "esp_random.h"
#include "ui/vars.h"
#include "esp_http_client.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "nvs.h"
#include "cJSON.h"
#include <stdio.h>
#include <string.h>

static const char *TAG="GW_WEB";
static portMUX_TYPE web_lock=portMUX_INITIALIZER_UNLOCKED;
static char camera_ip[16];
static int camera_error; /* 0:none, 1:upstream busy, 2:unreachable */
static void set_camera_error(int error) {portENTER_CRITICAL(&web_lock);camera_error=error;portEXIT_CRITICAL(&web_lock);}
static httpd_handle_t camera_server;
extern volatile uint32_t g_last_cmd_ts_ms;
extern bool gateway_voice_aeb_applied(void);

static void source_copy(char out[16]) {
    portENTER_CRITICAL(&web_lock);
    memcpy(out,camera_ip,16);
    portEXIT_CRITICAL(&web_lock);
}
static bool private_ipv4(const char *s) {
    if (!s || strlen(s)>15) return false;
    if (!*s) return true; /* Explicitly unconfigured, no guessed camera address. */
    unsigned a,b,c,d; char tail;
    if (sscanf(s,"%u.%u.%u.%u%c",&a,&b,&c,&d,&tail)!=4 || a>255 || b>255 || c>255 || d<1 || d>254) return false;
    char canonical[16];snprintf(canonical,sizeof(canonical),"%u.%u.%u.%u",a,b,c,d);
    if (strcmp(s,canonical)) return false;
    /* No arbitrary URL, external host, redirects, loopback or metadata endpoint. */
    return a==10 || (a==172 && b>=16 && b<=31) || (a==192 && b==168);
}
void gateway_web_metadata(char *out,size_t size) {
    char ip[16];source_copy(ip);
    portENTER_CRITICAL(&web_lock);int error=camera_error;portEXIT_CRITICAL(&web_lock);
    gateway_snapshot_t s;gateway_state_snapshot(&s);
    uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
    bool aeb=s.ecu_online && get_var_adas_aeb() && ((s.brake_valid && s.brake_active) || gateway_voice_aeb_applied());
    snprintf(out,size,"{\"camera_ip\":\"%s\",\"camera_proxy_ready\":%s,\"camera_error\":%d,\"signal_feedback\":null,\"turn_feedback\":null,\"command_age_ms\":%lu,\"alert_id\":%d,\"aeb_active\":%s}",ip,camera_server?"true":"false",error,(unsigned long)(now-g_last_cmd_ts_ms),(int)get_var_alert_id(),aeb?"true":"false");
}
static cJSON *body_json(httpd_req_t *r) {
    if (r->content_len<=0 || r->content_len>=96) return NULL;
    char body[96];int used=0;
    while (used<r->content_len) {
        int n=httpd_req_recv(r,body+used,r->content_len-used);
        if (n<=0) return NULL;
        used+=n;
    }
    body[used]=0;return cJSON_Parse(body);
}
/* Speaker only: preserve volume, ADAS toggles, motor mode and all GPIO logic. */
static void speaker_json(char *out,size_t capacity) {
    voice_settings_t s;voice_settings_get(&s);
    int side=get_var_adas_ldw()?voice_ldw_side():0;
    snprintf(out,capacity,"{\"ok\":true,\"ready\":%s,\"enabled\":%s,\"ldw_side\":%d}",s.ready?"true":"false",s.enabled?"true":"false",side);
}
static esp_err_t speaker_status(httpd_req_t *r) {
    char out[128];speaker_json(out,sizeof(out));
    httpd_resp_set_type(r,"application/json");httpd_resp_set_hdr(r,"Cache-Control","no-store");
    return httpd_resp_sendstr(r,out);
}
static esp_err_t speaker_update(httpd_req_t *r) {
    char ct[64];
    if(httpd_req_get_hdr_value_str(r,"Content-Type",ct,sizeof(ct))!=ESP_OK || strncmp(ct,"application/json",16))
        return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"JSON required");
    cJSON *j=body_json(r);
    if(!j)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid JSON");
    const cJSON *e=cJSON_GetObjectItemCaseSensitive(j,"enabled");
    bool valid=cJSON_IsObject(j)&&cJSON_IsBool(e);
    bool enabled=cJSON_IsTrue(e);
    cJSON_Delete(j);
    if(!valid)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"enabled boolean required");
    voice_settings_t s;voice_settings_get(&s);
    if(!s.ready){httpd_resp_set_status(r,"503 Service Unavailable");return httpd_resp_sendstr(r,"Speaker unavailable");}
    voice_speaker_set_enabled(enabled);
    return speaker_status(r);
}
/* Configuration changes are applied by the existing CYD UI task. */
static int adas_pending;
static bool adas_value;
static bool adas_ready;
static bool adas_values[4];
static int64_t adas_enqueued;
static uint32_t aeb_boot, aeb_revision;
static char aeb_request_id[17], aeb_ack[17];
static bool aeb_applied;

/* CYD_F103_AEB_ACK_V1 */
static bool aeb_known, aeb_waiting, aeb_expected, aeb_received;
static int64_t aeb_deadline, aeb_retry_after;

static void finish_adas_request(bool applied) {
    if (*aeb_request_id) {
        memcpy(aeb_ack,aeb_request_id,sizeof(aeb_ack));
        aeb_applied=applied;
        aeb_request_id[0]='\0';
    }
    adas_pending=0;
}

void gateway_web_aeb_ack(bool value) {
    portENTER_CRITICAL(&web_lock);
    if (aeb_waiting && value==aeb_expected && esp_timer_get_time()<=aeb_deadline)
        aeb_received=true;
    portEXIT_CRITICAL(&web_lock);
}

bool gateway_web_aeb_confirmed(void) {
    portENTER_CRITICAL(&web_lock);
    bool confirmed=aeb_known && !aeb_waiting && adas_pending!=2;
    portEXIT_CRITICAL(&web_lock);
    return confirmed;
}

const char *gateway_web_aeb_caption(void) {
    portENTER_CRITICAL(&web_lock);
    const char *caption=(aeb_waiting || adas_pending==2) ? "Cho ACK F103" :
                        aeb_known ? (adas_values[1] ? "AEB: Bat" : "AEB: Tat") :
                                    "Chua dong bo";
    portEXIT_CRITICAL(&web_lock);
    return caption;
}

void gateway_web_request_aeb(bool value) {
    portENTER_CRITICAL(&web_lock);
    if (adas_ready && !adas_pending && aeb_known && !aeb_waiting) {
        adas_pending=2;
        adas_value=value;
        aeb_request_id[0]='\0';
        adas_enqueued=esp_timer_get_time();
    }
    portEXIT_CRITICAL(&web_lock);
}

/* Run on the CYD UI task. Only a matching F103 ACK commits an AEB change. */
static void aeb_tick(bool online) {
    int64_t now=esp_timer_get_time();
    const char *send=NULL;
    portENTER_CRITICAL(&web_lock);
    if (!online) {
        aeb_known=false;
        aeb_waiting=false;
        aeb_retry_after=0;
        if (adas_pending==2) finish_adas_request(false);
    } else if (aeb_waiting) {
        if (aeb_received) {
            aeb_waiting=false;
            aeb_known=true;
            set_var_adas_aeb(aeb_expected);
            if (adas_values[1]!=aeb_expected) {
                adas_values[1]=aeb_expected;
                ++aeb_revision;
            }
            if (adas_pending==2) finish_adas_request(true);
        } else if (now>=aeb_deadline) {
            aeb_waiting=false;
            aeb_known=false;
            aeb_retry_after=now+250000;
            if (adas_pending==2) finish_adas_request(false);
        }
    } else {
        if (adas_pending==2 &&
            (now-adas_enqueued>750000)) {
            finish_adas_request(false);
        }
        if (adas_pending==2 || (!aeb_known && now>=aeb_retry_after)) {
            /* Recover to AEB ON at startup, reconnect or timeout. */
            aeb_expected=adas_pending==2 ? adas_value : true;
            aeb_waiting=true;
            aeb_received=false;
            aeb_deadline=now+650000;
            send=aeb_expected ? "AEB:ON\n" : "AEB:OFF\n";
        }
    }
    portEXIT_CRITICAL(&web_lock);
    if (send && gateway_uart_send(send)!=(int)strlen(send)) {
        portENTER_CRITICAL(&web_lock);
        aeb_deadline=now;
        portEXIT_CRITICAL(&web_lock);
    }
}

void gateway_web_adas_tick(void) {
    gateway_snapshot_t snapshot;
    gateway_state_snapshot(&snapshot);
    aeb_tick(snapshot.ecu_online);
    portENTER_CRITICAL(&web_lock);
    if (!aeb_boot) { aeb_boot=esp_random(); if (!aeb_boot) aeb_boot=1; }
    int action=adas_pending==2 ? 0 : adas_pending;bool value=adas_value;
    portEXIT_CRITICAL(&web_lock);
    switch(action) {
        case 1:set_var_adas_fcw(value);break;
        case 3:set_var_adas_ldw(value);break;
        case 4:set_var_adas_lka(value);break;
        default:break;
    }
    bool values[4]={get_var_adas_fcw(),get_var_adas_aeb(),get_var_adas_ldw(),get_var_adas_lka()};
    portENTER_CRITICAL(&web_lock);
    memcpy(adas_values,values,sizeof(values));adas_ready=true;
    if(action)adas_pending=0;
    portEXIT_CRITICAL(&web_lock);
}
static void adas_json(char *out,size_t capacity,bool include_ack) {
    uint32_t boot,revision;
    char ack[17];
    bool applied;
    bool ready,pending,v[4],confirmed;
    portENTER_CRITICAL(&web_lock);
    ready=adas_ready;pending=adas_pending!=0;memcpy(v,adas_values,sizeof(v));
    confirmed=aeb_known&&!aeb_waiting&&adas_pending!=2;
    boot=aeb_boot;revision=aeb_revision;applied=aeb_applied;
    memcpy(ack,aeb_ack,sizeof(ack));
    portEXIT_CRITICAL(&web_lock);
    char mode;uint8_t mask;
    bool feedback=voice_lamp_snapshot(&mode,&mask);
    gateway_snapshot_t s;gateway_state_snapshot(&s);
    snprintf(out,capacity,"{\"ok\":true,\"ready\":%s,\"pending\":%s,\"fcw\":%s,\"aeb\":%s,\"ldw\":%s,\"lka\":%s,\"ecu_online\":%s,\"lamp_valid\":%s,\"lamp_mode\":\"%c\",\"lamp_mask\":%u,\"aeb_confirmed\":%s}",
        ready?"true":"false",pending?"true":"false",v[0]?"true":"false",v[1]?"true":"false",v[2]?"true":"false",v[3]?"true":"false",s.ecu_online?"true":"false",feedback&&s.ecu_online?"true":"false",mode,(unsigned)mask,confirmed&&s.ecu_online?"true":"false");
    size_t used=strlen(out);
    if (include_ack && used && out[used-1]=='}') {
        snprintf(out+used-1,capacity-used+1,
                 ",\"aeb_protocol\":1,\"boot\":%lu,\"revision\":%lu,\"ack\":\"%s\",\"applied\":%s}",
                 (unsigned long)boot,(unsigned long)revision,ack,applied?"true":"false");
    }
}
static esp_err_t adas_status(httpd_req_t *r) {
    char out[384];adas_json(out,sizeof(out),true);
    httpd_resp_set_type(r,"application/json");httpd_resp_set_hdr(r,"Cache-Control","no-store");
    return httpd_resp_sendstr(r,out);
}
static bool aeb_u32(const cJSON *item,uint32_t *out) {
    if (!cJSON_IsNumber(item) || !(item->valuedouble>=0 &&
        item->valuedouble<=UINT32_MAX)) return false;
    uint32_t value=(uint32_t)item->valuedouble;
    if (item->valuedouble!=value) return false;
    *out=value;
    return true;
}
static esp_err_t adas_update(httpd_req_t *r) {
    char ct[64];
    if(httpd_req_get_hdr_value_str(r,"Content-Type",ct,sizeof(ct))!=ESP_OK||strncmp(ct,"application/json",16))
        return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"JSON required");
    cJSON *j=body_json(r);
    if(!j)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid JSON");
    cJSON *f=cJSON_GetObjectItemCaseSensitive(j,"feature"),*v=cJSON_GetObjectItemCaseSensitive(j,"value");
    int action=0;bool value=cJSON_IsTrue(v);
    if(cJSON_IsString(f)&&cJSON_IsBool(v)){
        if(!strcmp(f->valuestring,"fcw"))action=1;
        else if(!strcmp(f->valuestring,"aeb"))action=2;
        else if(!strcmp(f->valuestring,"ldw"))action=3;
        else if(!strcmp(f->valuestring,"lka"))action=4;
    }
    const cJSON *id=cJSON_GetObjectItemCaseSensitive(j,"id");
    bool remote_aeb=action==2 && id!=NULL;
    uint32_t boot=0,revision=0;
    char request[17]={0};
    if (remote_aeb) {
        char token[65];
        if (httpd_req_get_hdr_value_str(r,"X-ADAS-Key",token,sizeof(token))!=ESP_OK ||
            strcmp(token,GATEWAY_PAIRING_TOKEN)!=0) {
            cJSON_Delete(j);
            return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Pairing required");
        }
        if (!cJSON_IsString(id) || strlen(id->valuestring)!=16 ||
            strspn(id->valuestring,"0123456789abcdef")!=16 ||
            !aeb_u32(cJSON_GetObjectItemCaseSensitive(j,"boot"),&boot) ||
            !aeb_u32(cJSON_GetObjectItemCaseSensitive(j,"revision"),&revision)) {
            cJSON_Delete(j);
            return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid AEB request");
        }
        memcpy(request,id->valuestring,16);
    }
    cJSON_Delete(j);
    if(!action)return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid feature");
    if(action==2 && !value && !remote_aeb)
        return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Use touchscreen or paired Tool 03");
    portENTER_CRITICAL(&web_lock);
    bool duplicate=remote_aeb && boot==aeb_boot && *aeb_ack && !strcmp(request,aeb_ack);
    bool accept=adas_ready&&!adas_pending&&
                (action!=2 || (aeb_known&&!aeb_waiting))&&
                (!remote_aeb || (boot==aeb_boot && revision==aeb_revision));
    if(accept && !duplicate){
        adas_pending=action;
        adas_value=value;
        if(action==2) {
            adas_enqueued=esp_timer_get_time();
            memcpy(aeb_request_id,request,sizeof(aeb_request_id));
        }
    }
    portEXIT_CRITICAL(&web_lock);
    if(!accept && !duplicate){httpd_resp_set_status(r,"409 Conflict");return httpd_resp_sendstr(r,"ADAS busy");}
    return adas_status(r);
}
static esp_err_t signal_handler(httpd_req_t *r) {
    char ct[64];
    if(httpd_req_get_hdr_value_str(r,"Content-Type",ct,sizeof(ct))!=ESP_OK||strncmp(ct,"application/json",16))return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"JSON required");
    cJSON *j=body_json(r);
    if (!j) return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid JSON");
    cJSON *signal=cJSON_GetObjectItemCaseSensitive(j,"signal");
    char value=0;
    if(cJSON_IsString(signal) && strlen(signal->valuestring)==1 && strchr("LRHO",signal->valuestring[0])) value=signal->valuestring[0];
    cJSON_Delete(j);
    if (!value) return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Use L/R/H/O");
    gateway_snapshot_t s;gateway_state_snapshot(&s);
    if (!s.ecu_online) {
        httpd_resp_set_status(r,"503 Service Unavailable");
        return httpd_resp_sendstr(r,"ECU offline; signal not sent");
    }
    char command[]={value,'\n',0};
    if (gateway_uart_send(command)!=2) return httpd_resp_send_err(r,HTTPD_500_INTERNAL_SERVER_ERROR,"UART write failed");
    httpd_resp_set_type(r,"application/json");
    /* ACK:F103 is only a heartbeat. Never claim it confirms the lamp state. */
    return httpd_resp_sendstr(r,"{\"ok\":true,\"sent\":true,\"confirmed\":false}");
}
static esp_err_t source_handler(httpd_req_t *r) {
    cJSON *j=body_json(r);
    if (!j) return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Invalid JSON");
    cJSON *ip=cJSON_GetObjectItemCaseSensitive(j,"ip");char next[16]={0};
    bool valid=cJSON_IsString(ip) && private_ipv4(ip->valuestring);
    if(valid)snprintf(next,sizeof(next),"%s",ip->valuestring);
    cJSON_Delete(j);
    if(!valid) return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Private IPv4 required");
    nvs_handle_t h;esp_err_t e=nvs_open("cyd_web",NVS_READWRITE,&h);
    if(e==ESP_OK) {e=nvs_set_str(h,"camera_ip",next);if(e==ESP_OK)e=nvs_commit(h);nvs_close(h);}
    if(e!=ESP_OK)return httpd_resp_send_err(r,HTTPD_500_INTERNAL_SERVER_ERROR,"Cannot save camera source");
    portENTER_CRITICAL(&web_lock);memcpy(camera_ip,next,sizeof(camera_ip));portEXIT_CRITICAL(&web_lock);
    httpd_resp_set_type(r,"application/json");return httpd_resp_sendstr(r,"{\"ok\":true}");
}
static esp_err_t capture_proxy(httpd_req_t *r) {
    char ip[16];source_copy(ip);
    if(!*ip)return httpd_resp_send_err(r,HTTPD_404_NOT_FOUND,"Camera source not configured");
    char url[64];snprintf(url,sizeof(url),"http://%s/capture",ip);
    esp_http_client_config_t cfg={.url=url,.timeout_ms=500,.buffer_size=1024,.buffer_size_tx=256,.disable_auto_redirect=true,.keep_alive_enable=false};
    esp_http_client_handle_t client=esp_http_client_init(&cfg);
    if(!client)return httpd_resp_send_err(r,HTTPD_500_INTERNAL_SERVER_ERROR,"Camera client allocation failed");
    esp_http_client_set_header(client,"Connection","close");
    int upstream_error=2;
    esp_err_t result=ESP_FAIL;bool sent=false;size_t total=0;uint8_t chunk[1024];
    int64_t deadline=esp_timer_get_time()+2000000;
    if(esp_http_client_open(client,0)!=ESP_OK)goto done;
    int64_t length=esp_http_client_fetch_headers(client);
    if(esp_http_client_get_status_code(client)!=200) {
        char reason[192];int n=esp_http_client_read(client,reason,sizeof(reason)-1);
        if(n>0) {reason[n]=0;if(strstr(reason,"busy") || strstr(reason,"Stream active"))upstream_error=1;}
        goto done;
    }
    if(length<=0 || length>128*1024)goto done;
    while(total<(size_t)length && esp_timer_get_time()<deadline) {
        int n=esp_http_client_read(client,(char *)chunk,sizeof(chunk));
        if(n<=0)goto done;
        if(!sent) {
            if(n<2 || chunk[0]!=0xff || chunk[1]!=0xd8)goto done;
            httpd_resp_set_type(r,"image/jpeg");httpd_resp_set_hdr(r,"Cache-Control","no-store");
        }
        sent=true;
        if(httpd_resp_send_chunk(r,(char *)chunk,n)!=ESP_OK)goto done;
        total+=(size_t)n;
    }
    if(total==(size_t)length)result=httpd_resp_send_chunk(r,NULL,0);
done:
    set_camera_error(result==ESP_OK?0:upstream_error);
    esp_http_client_close(client);esp_http_client_cleanup(client);
    if(result!=ESP_OK && !sent) {
        httpd_resp_set_status(r,"503 Service Unavailable");
        return httpd_resp_sendstr(r,"Camera unreachable from CYD");
    }
    return result;
}
esp_err_t gateway_web_register(httpd_handle_t server) {
    nvs_handle_t h;size_t size=sizeof(camera_ip);
    if(nvs_open("cyd_web",NVS_READONLY,&h)==ESP_OK) {
        if(nvs_get_str(h,"camera_ip",camera_ip,&size)!=ESP_OK || !private_ipv4(camera_ip))camera_ip[0]=0;
        nvs_close(h);
    }
    httpd_uri_t signal={.uri="/api/car/signal",.method=HTTP_POST,.handler=signal_handler};
    httpd_uri_t source={.uri="/api/camera/source",.method=HTTP_POST,.handler=source_handler};
    esp_err_t e=httpd_register_uri_handler(server,&signal);if(e!=ESP_OK)return e;
    e=httpd_register_uri_handler(server,&source);if(e!=ESP_OK)return e;
    httpd_uri_t speaker_get={.uri="/api/car/speaker",.method=HTTP_GET,.handler=speaker_status};
    httpd_uri_t speaker_post={.uri="/api/car/speaker",.method=HTTP_POST,.handler=speaker_update};
    e=httpd_register_uri_handler(server,&speaker_get);if(e!=ESP_OK)return e;
    e=httpd_register_uri_handler(server,&speaker_post);if(e!=ESP_OK)return e;
    httpd_uri_t adas_get={.uri="/api/car/adas",.method=HTTP_GET,.handler=adas_status};
    httpd_uri_t adas_post={.uri="/api/car/adas",.method=HTTP_POST,.handler=adas_update};
    e=httpd_register_uri_handler(server,&adas_get);if(e!=ESP_OK)return e;
    e=httpd_register_uri_handler(server,&adas_post);if(e!=ESP_OK)return e;
    /* Dedicated server/task: slow upstream camera reads cannot block control HTTP. */
    httpd_config_t cfg=HTTPD_DEFAULT_CONFIG();cfg.server_port=82;cfg.ctrl_port=32771;
    cfg.stack_size=6144;cfg.max_open_sockets=2;cfg.max_uri_handlers=1;cfg.lru_purge_enable=true;
    cfg.recv_wait_timeout=1;cfg.send_wait_timeout=1;
    e=httpd_start(&camera_server,&cfg);
    if(e!=ESP_OK) {camera_server=NULL;ESP_LOGW(TAG,"Camera proxy unavailable: %s",esp_err_to_name(e));return ESP_OK;}
    httpd_uri_t frame={.uri="/capture",.method=HTTP_GET,.handler=capture_proxy};
    e=httpd_register_uri_handler(camera_server,&frame);
    if(e!=ESP_OK) {httpd_stop(camera_server);camera_server=NULL;ESP_LOGW(TAG,"Camera proxy route unavailable");}
    return ESP_OK;
}

void gateway_web_telemetry_json(char *adas,size_t adas_size,char *speaker,size_t speaker_size) {
    adas_json(adas,adas_size,false);speaker_json(speaker,speaker_size);
}

/* TOOL03_AEB_F103_ACK */
