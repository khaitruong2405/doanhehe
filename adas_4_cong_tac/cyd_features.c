/* ADAS_FEATURE_SYNC_V1 */
static bool feature_known;
static uint8_t feature_mask;
static uint8_t expected_mask;
static bool feature_waiting, feature_acked;
static int feature_action;
static uint32_t feature_boot, feature_revision, feature_nonce;
static uint32_t expected_nonce;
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
    bool known = feature_known && !feature_waiting && !feature_action;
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
        feature_mask = (get_var_adas_fcw() ? 1U : 0U) |
            (get_var_adas_aeb() ? 2U : 0U) | (get_var_adas_ldw() ? 4U : 0U);
    }
    if (!status.ecu_online) {
        feature_known = false;
        feature_waiting = false;
        feature_retry = 0;
        if (feature_action) finish_feature(false);
    } else if (feature_waiting) {
        if (feature_acked) {
            feature_waiting = false;
            feature_known = true;
            if (feature_mask != expected_mask) ++feature_revision;
            feature_mask = expected_mask;
            set_var_adas_fcw((feature_mask & 1U) != 0);
            set_var_adas_aeb((feature_mask & 2U) != 0);
            set_var_adas_ldw((feature_mask & 4U) != 0);
            set_var_adas_lka((feature_mask & 8U) != 0);
            if (feature_action) finish_feature(true);
        } else if (now >= feature_deadline) {
            feature_waiting = false;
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
    uint32_t boot, revision;
    char ack[17];
    portENTER_CRITICAL(&web_lock);
    known = feature_known && !feature_waiting && !feature_action;
    pending = feature_waiting || feature_action;
    mask = feature_mask;
    applied = feature_applied;
    boot = feature_boot;
    revision = feature_revision;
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
            ",\"features_protocol\":1,\"boot\":%lu,\"revision\":%lu,\"ack\":\"%s\",\"applied\":%s}",
            (unsigned long)boot, (unsigned long)revision, ack, applied ? "true" : "false");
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

