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
extern bool gateway_voice_lka_applied(void);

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
    gateway_snapshot_t snap; gateway_state_snapshot(&snap);
    bool aeb = snap.ecu_online && get_var_adas_aeb() &&
        ((snap.brake_valid && snap.brake_active) || gateway_voice_aeb_applied());
    int fcw = get_var_adas_fcw() ? gateway_state_get_fcw() : 0;
    bool lka = get_var_adas_lka() && gateway_voice_lka_applied();
    snprintf(out,capacity,"{\"ok\":true,\"ready\":%s,\"enabled\":%s,\"ldw_side\":%d,\"voice_protocol\":1,\"aeb_active\":%s,\"fcw_level\":%d,\"lka_active\":%s}",
        s.ready?"true":"false",s.enabled?"true":"false",side,aeb?"true":"false",fcw,lka?"true":"false");
}
static esp_err_t speaker_status(httpd_req_t *r) {
    char out[256];speaker_json(out,sizeof(out));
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
/* ADAS_FEATURE_SYNC_V1 */
static bool feature_known;
static uint8_t feature_mask;
static uint8_t expected_mask;
static bool feature_waiting, feature_acked;
static int feature_action;
static uint32_t feature_boot, feature_revision, feature_nonce;
static uint32_t expected_nonce;
static uint32_t lka_generation;

bool gateway_web_lka_generation(uint32_t generation)
{
    portENTER_CRITICAL(&web_lock);
    bool allowed = feature_known && feature_action != 4 &&
        (feature_mask & 8U) != 0 && lka_generation == generation;
    portEXIT_CRITICAL(&web_lock);
    return allowed;
}
static int64_t feature_deadline, feature_retry, feature_enqueued;
static char pending_id[17], confirmed_id[17];
static bool feature_applied;

static void finish_feature(bool applied)
{
    if (*pending_id) {
        memcpy(confirmed_id, pending_id, sizeof(confirmed_id));
        feature_applied = applied;
    }
    pending_id[0] = 0;
    feature_action = 0;
}

static void queue_feature(int action, bool value, const char *id)
{
    if (action == 4 && ((feature_mask & 8U) != 0) != value) ++lka_generation;
    feature_action = action;
    feature_enqueued = esp_timer_get_time();
    expected_mask = value ? (feature_mask | (1U << (action-1))) :
                            (feature_mask & ~(1U << (action-1)));
    if (id) memcpy(pending_id, id, sizeof(pending_id));
    else pending_id[0] = 0;
}

void gateway_web_request_feature(unsigned index, bool value)
{
    if (index < 1 || index > 4) return;
    portENTER_CRITICAL(&web_lock);
    if (feature_known && !feature_waiting && !feature_action) {
        queue_feature(index, value, NULL);
    }
    portEXIT_CRITICAL(&web_lock);
}

void gateway_web_feature_ack(uint32_t nonce, uint8_t mask)
{
    portENTER_CRITICAL(&web_lock);
    if (feature_waiting && nonce == expected_nonce && mask == expected_mask &&
        esp_timer_get_time() <= feature_deadline) {
        feature_acked = true;
    }
    portEXIT_CRITICAL(&web_lock);
}

bool gateway_web_aeb_confirmed(void)
{
    portENTER_CRITICAL(&web_lock);
    bool known = feature_known && !feature_waiting && !feature_action && (feature_mask & 2U);
    portEXIT_CRITICAL(&web_lock);
    return known;
}

const char *gateway_web_aeb_caption(void)
{
    portENTER_CRITICAL(&web_lock);
    const char *caption = feature_waiting || feature_action ? "Cho ACK F103" :
        !feature_known ? "Chua dong bo" : (feature_mask & 2U) ? "AEB: Bat" : "AEB: Tat";
    portEXIT_CRITICAL(&web_lock);
    return caption;
}

void gateway_web_adas_tick(void)
{
    gateway_snapshot_t status;
    gateway_state_snapshot(&status);
    int64_t now = esp_timer_get_time();
    char tx[20] = {0};
    portENTER_CRITICAL(&web_lock);
    if (!feature_boot) {
        feature_boot = esp_random();
        if (!feature_boot) feature_boot = 1;
        feature_nonce = feature_boot;
        lka_generation = feature_boot;
        feature_mask = (get_var_adas_fcw() ? 1U : 0U) |
            (get_var_adas_aeb() ? 2U : 0U) | (get_var_adas_ldw() ? 4U : 0U);
    }
    if (!status.ecu_online) {
        if (feature_known) ++lka_generation;
        feature_known = false;
        feature_waiting = false;
        feature_retry = 0;
        if (feature_action) finish_feature(false);
    } else if (feature_waiting) {
        if (feature_acked) {
            feature_waiting = false;
            feature_known = true;
            if (feature_mask != expected_mask) ++feature_revision;
            if ((feature_mask ^ expected_mask) & 8U) ++lka_generation;
            feature_mask = expected_mask;
            set_var_adas_fcw((feature_mask & 1U) != 0);
            set_var_adas_aeb((feature_mask & 2U) != 0);
            set_var_adas_ldw((feature_mask & 4U) != 0);
            set_var_adas_lka((feature_mask & 8U) != 0);
            if (feature_action) finish_feature(true);
        } else if (now >= feature_deadline) {
            feature_waiting = false;
            if (feature_known) ++lka_generation;
            feature_known = false;
            feature_retry = now + 250000;
            if (feature_action) finish_feature(false);
        }
    } else if (feature_action && now - feature_enqueued > 1000000) {
        finish_feature(false);
    } else if (feature_action || (!feature_known && now >= feature_retry)) {
        if (!feature_action) expected_mask = (feature_mask | 2U) & ~8U;
        expected_nonce = ++feature_nonce;
        feature_waiting = true;
        feature_acked = false;
        feature_deadline = now + 900000;
        snprintf(tx, sizeof(tx), "CFG4:%08lX:%X\n", (unsigned long)expected_nonce,
                 (unsigned)expected_mask);
    }
    portEXIT_CRITICAL(&web_lock);
    if (*tx && gateway_uart_send(tx) != (int)strlen(tx)) {
        portENTER_CRITICAL(&web_lock);
        feature_deadline = now;
        portEXIT_CRITICAL(&web_lock);
    }
}

static void adas_json(char *out, size_t capacity, bool include_ack)
{
    bool known, pending, applied;
    uint8_t mask;
    uint32_t boot, revision, generation;
    char ack[17];
    portENTER_CRITICAL(&web_lock);
    known = feature_known && !feature_waiting && !feature_action;
    pending = feature_waiting || feature_action;
    mask = feature_mask;
    applied = feature_applied;
    boot = feature_boot;
    revision = feature_revision;
    generation = lka_generation;
    memcpy(ack, confirmed_id, sizeof(ack));
    portEXIT_CRITICAL(&web_lock);
    gateway_snapshot_t current;
    gateway_state_snapshot(&current);
    const char *online = current.ecu_online ? "true" : "false";
    const char *confirmed = known && current.ecu_online ? "true" : "false";
    char lamp = 'O';
    uint8_t lamp_mask = 0;
    bool lamp_valid = voice_lamp_snapshot(&lamp, &lamp_mask);
    int used = snprintf(out, capacity,
        "{\"ok\":true,\"ready\":%s,\"pending\":%s,\"fcw\":%s,\"aeb\":%s,\"ldw\":%s,\"lka\":%s,"
        "\"ecu_online\":%s,\"lamp_valid\":%s,\"lamp_mode\":\"%c\",\"lamp_mask\":%u,\"aeb_confirmed\":%s}",
        boot ? "true" : "false", pending ? "true" : "false", mask & 1U ? "true" : "false",
        mask & 2U ? "true" : "false", mask & 4U ? "true" : "false", mask & 8U ? "true" : "false",
        online, lamp_valid && current.ecu_online ? "true" : "false", lamp, (unsigned)lamp_mask, confirmed);
    if (used <= 0 || (size_t)used >= capacity) {
        snprintf(out, capacity, "{}");
        return;
    }
    if (include_ack) {
        size_t offset = (size_t)used - 1;
        int extra = snprintf(out + offset, capacity - offset,
            ",\"features_protocol\":1,\"protocol\":2,\"lka_generation\":%lu,\"boot\":%lu,\"revision\":%lu,\"ack\":\"%s\",\"applied\":%s}",
            (unsigned long)generation, (unsigned long)boot, (unsigned long)revision, ack, applied ? "true" : "false");
        if (extra < 0 || (size_t)extra >= capacity - offset) snprintf(out, capacity, "{}");
    }
}

static esp_err_t adas_status(httpd_req_t *r)
{
    char out[384];
    adas_json(out, sizeof(out), true);
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, out);
}

static bool feature_u32(const cJSON *item, uint32_t *out)
{
    if (!cJSON_IsNumber(item) || !(item->valuedouble >= 0 &&
        item->valuedouble <= UINT32_MAX)) return false;
    uint32_t value = (uint32_t)item->valuedouble;
    if (item->valuedouble != value) return false;
    *out = value;
    return true;
}

static esp_err_t adas_update(httpd_req_t *r)
{
    char token[65];
    if (httpd_req_get_hdr_value_str(r, "X-ADAS-Key", token, sizeof(token)) != ESP_OK ||
        !*GATEWAY_PAIRING_TOKEN || strcmp(token, GATEWAY_PAIRING_TOKEN)) {
        return httpd_resp_send_err(r, HTTPD_403_FORBIDDEN, "Pairing required");
    }
    cJSON *j = body_json(r);
    if (!j) return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid JSON");
    const cJSON *f = cJSON_GetObjectItemCaseSensitive(j, "feature");
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(j, "value");
    const cJSON *id = cJSON_GetObjectItemCaseSensitive(j, "id");
    static const char *const names[] = {"fcw", "aeb", "ldw", "lka"};
    int action = 0;
    if (cJSON_IsString(f)) {
        for (int i = 0; i < 4; ++i) {
            if (!strcmp(f->valuestring, names[i])) action = i + 1;
        }
    }
    bool value = cJSON_IsTrue(v);
    uint32_t boot = 0, revision = 0;
    char request[17] = {0};
    bool valid = action && cJSON_IsBool(v) && cJSON_IsString(id) &&
        strlen(id->valuestring) == 16 && strspn(id->valuestring, "0123456789abcdef") == 16 &&
        feature_u32(cJSON_GetObjectItemCaseSensitive(j, "boot"), &boot) &&
        feature_u32(cJSON_GetObjectItemCaseSensitive(j, "revision"), &revision);
    if (valid) memcpy(request, id->valuestring, 16);
    cJSON_Delete(j);
    if (!valid) return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid ADAS request");

    gateway_snapshot_t status;
    gateway_state_snapshot(&status);
    portENTER_CRITICAL(&web_lock);
    bool duplicate = boot == feature_boot && !strcmp(request, confirmed_id);
    bool accepted = status.ecu_online && boot == feature_boot && revision == feature_revision &&
        feature_known && !feature_waiting && !feature_action;
    if (accepted && !duplicate) queue_feature(action, value, request);
    portEXIT_CRITICAL(&web_lock);
    if (!accepted && !duplicate) {
        httpd_resp_set_status(r, "409 Conflict");
        return httpd_resp_sendstr(r, "ADAS busy, offline or revision changed");
    }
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
    adas_json(adas,adas_size,true);speaker_json(speaker,speaker_size);
}

/* TOOL03_AEB_F103_ACK */

/* ADAS_FEATURE_SYNC_V1 */

/* CYD_LKA_SESSION_V1 */

/* CYD_COMBINED_ADAS_POLL_V1 */
