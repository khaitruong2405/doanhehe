"""Restore the LKA lease checks on the CYD four-switch firmware."""
import argparse
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARK = 'CYD_LKA_SESSION_V1'


def replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f'Unexpected CYD source near: {before.splitlines()[0]}')
    return text.replace(before, after, 1)


def patch_web(text):
    text = replace(text, 'static uint32_t expected_nonce;', '''static uint32_t expected_nonce;
static uint32_t lka_generation;

bool gateway_web_lka_generation(uint32_t generation)
{
    portENTER_CRITICAL(&web_lock);
    bool allowed = feature_known && feature_action != 4 &&
        (feature_mask & 8U) != 0 && lka_generation == generation;
    portEXIT_CRITICAL(&web_lock);
    return allowed;
}''')
    text = replace(text, '    feature_action = action;', '''    if (action == 4 && ((feature_mask & 8U) != 0) != value) ++lka_generation;
    feature_action = action;''')
    text = replace(text, '        feature_nonce = feature_boot;',
                   '        feature_nonce = feature_boot;\n        lka_generation = feature_boot;')
    text = replace(text, '    if (!status.ecu_online) {\n        feature_known = false;',
                   '    if (!status.ecu_online) {\n        if (feature_known) ++lka_generation;\n        feature_known = false;')
    text = replace(text, '            if (feature_mask != expected_mask) ++feature_revision;',
                   '''            if (feature_mask != expected_mask) ++feature_revision;
            if ((feature_mask ^ expected_mask) & 8U) ++lka_generation;''')
    text = replace(text, '            feature_waiting = false;\n            feature_known = false;',
                   '            feature_waiting = false;\n            if (feature_known) ++lka_generation;\n            feature_known = false;')
    text = replace(text, '    uint32_t boot, revision;', '    uint32_t boot, revision, generation;')
    text = replace(text, '    revision = feature_revision;',
                   '    revision = feature_revision;\n    generation = lka_generation;')
    text = replace(text, r'\"features_protocol\":1,\"boot\":%lu',
                   r'\"features_protocol\":1,\"protocol\":2,\"lka_generation\":%lu,\"boot\":%lu')
    return replace(text, '            (unsigned long)boot, (unsigned long)revision,',
                   '            (unsigned long)generation, (unsigned long)boot, (unsigned long)revision,')


def patch_http(text):
    text = replace(text, 'static uint32_t s_assist_trim_ms = 0;', '''static uint32_t s_assist_trim_ms = 0;
static uint32_t s_assist_generation = 0;''')
    text = replace(text, 'static const char *TAG = "GW_HTTP";',
                   'bool gateway_web_lka_generation(uint32_t generation);\n\nstatic const char *TAG = "GW_HTTP";')
    text = replace(text, '    bool trigger_stop = false;\n\n    portENTER_CRITICAL(&state_lock);',
                   '''    bool trigger_stop = false;
    gateway_snapshot_t assist_snapshot;
    gateway_state_snapshot(&assist_snapshot);

    portENTER_CRITICAL(&state_lock);''')
    text = replace(text, '        (s_assist_blocked || !s_assist_enabled || !s_assist_valid ||',
                   '''        (s_assist_blocked || !s_assist_enabled || !s_assist_valid ||
         !assist_snapshot.ecu_online || !gateway_web_lka_generation(s_assist_generation) ||''')
    text = replace(text, '        bool assisted = false;\n        bool assist_stop = false;',
                   '''        bool assisted = false;
        bool assist_stop = false;
        gateway_snapshot_t assist_snapshot;
        gateway_state_snapshot(&assist_snapshot);''')
    text = replace(text, '            bool fresh = s_assist_valid && (uint32_t)(now_t - s_assist_trim_ms) <= 500U;',
                   '''            bool fresh = s_assist_valid && (uint32_t)(now_t - s_assist_trim_ms) <= 500U &&
                assist_snapshot.ecu_online && gateway_web_lka_generation(s_assist_generation);''')
    text = replace(text, 'static esp_err_t assist_trim_post_handler(httpd_req_t *req) {\n    char buf[128];', '''static esp_err_t assist_trim_post_handler(httpd_req_t *req) {
    char token[65];
    if (!*GATEWAY_PAIRING_TOKEN ||
        httpd_req_get_hdr_value_str(req, "X-ADAS-Key", token, sizeof(token)) != ESP_OK ||
        strcmp(token, GATEWAY_PAIRING_TOKEN) != 0)
        return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "Pairing required");
    char buf[160];''')
    text = replace(text, '    bool enabled = cJSON_IsTrue(e);\n    bool valid = enabled && cJSON_IsTrue(v);', '''    bool enabled = cJSON_IsTrue(e);
    uint32_t generation = 0;
    if (enabled) {
        const cJSON *g = cJSON_GetObjectItemCaseSensitive(root, "generation");
        if (!cJSON_IsNumber(g) || !isfinite(g->valuedouble) ||
            g->valuedouble < 0.0 || g->valuedouble > UINT32_MAX ||
            floor(g->valuedouble) != g->valuedouble) {
            cJSON_Delete(root);
            return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Invalid LKA generation");
        }
        generation = (uint32_t)g->valuedouble;
        gateway_snapshot_t snap;
        gateway_state_snapshot(&snap);
        if (!snap.ecu_online || !gateway_web_lka_generation(generation)) {
            cJSON_Delete(root);
            return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "LKA session unavailable");
        }
    }
    bool valid = enabled && cJSON_IsTrue(v);''')
    return replace(text, '    s_assist_enabled = enabled;',
                   '    s_assist_enabled = enabled;\n    s_assist_generation = generation;')


def apply(root):
    folder = root/'firmware/ESP32_CYD/main'
    patches = {'gateway_web.c': patch_web, 'gateway_http.c': patch_http}
    updates = {}
    for name, patch in patches.items():
        path = folder/name
        raw = path.read_bytes()
        encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8'
        text = raw.decode(encoding).replace('\r\n', '\n')
        if MARK in text:
            continue
        text = patch(text) + f'\n/* {MARK} */\n'
        if b'\r\n' in raw:
            text = text.replace('\n', '\r\n')
        updates[path] = text.encode(encoding)
    if not updates:
        print('CYD LKA session already updated.')
        return
    backup = root/'saoluu'/datetime.now().strftime('CYD_LKA_%Y%m%d_%H%M%S_%f')
    backup.mkdir(parents=True)
    changed = []
    for path in updates:
        copy2(path, backup/path.name)
    try:
        for path, data in updates.items():
            temp = path.with_suffix('.lka_update.tmp')
            try:
                temp.write_bytes(data)
                temp.replace(path)
                changed.append(path)
            finally:
                temp.unlink(missing_ok=True)
    except OSError:
        for path in changed:
            copy2(backup/path.name, path)
        raise
    print(f'CYD LKA session updated. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
