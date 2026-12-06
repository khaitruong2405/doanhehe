"""Apply the four-feature configuration exchange to the existing AEB step 3 project."""
import argparse
import re
import ast
import json
from datetime import datetime
from pathlib import Path
from shutil import copy2

HERE = Path(__file__).resolve().parent
MARK = 'ADAS_FEATURE_SYNC_V1'

PARSER = r'''
static bool cfg4_hex(const char *p, unsigned length, uint32_t *out)
{
    uint32_t value = 0;
    for (unsigned i = 0; i < length; ++i) {
        unsigned ch = (unsigned char)p[i];
        if (ch >= '0' && ch <= '9') ch -= '0';
        else if (ch >= 'A' && ch <= 'F') ch = ch - 'A' + 10U;
        else return false;
        value = (value << 4) | ch;
    }
    *out = value;
    return true;
}
'''

def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'Unexpected source near: {old.strip().splitlines()[0]}')
    return s.replace(old, new, 1)


def between(s, start, end, value):
    i = s.index(start)
    j = s.index(end, i + len(start))
    return s[:i] + value + s[j:]


def f103(s):
    if 'F103_AEB_PWM_22_12' not in s:
        raise ValueError('F103 AEB patch is required before syncing features')
    c = r'''
/* A single request carries all four feature bits. F103 owns AEB actuation. */
static volatile uint8_t confirmed_feature_mask;
''' + PARSER + r'''
static bool apply_cfg4(const char *line)
{
    if (strlen(line) != 15 || strncmp(line, "CFG4:", 5) || line[13] != ':')
        return false;
    uint32_t nonce, mask;
    if (!cfg4_hex(line+5, 8, &nonce) || !cfg4_hex(line+14, 1, &mask))
        return false;
    (void)nonce;
    if (!Motor_OnLine((mask & 2U) ? "AEB:ON" : "AEB:OFF")) return false;
    confirmed_feature_mask = (uint8_t)mask;
    char ack[20] = "ACK:";
    memcpy(ack+4, line, 15);
    ack[18] = "0123456789ABCDEF"[confirmed_feature_mask];
    UartLink_SendLine(USART2, ack);
    return true;
}
'''
    if '#include <stdbool.h>' not in s:
        s = once(s, '#include "stm32f1xx_it.h"', '#include "stm32f1xx_it.h"\n#include <stdbool.h>')
    s = once(s, 'void USART2_IRQHandler(void)', c + '\nvoid USART2_IRQHandler(void)')
    return once(s, '                    Motor_OnLine(u2_rx_buf);',
                '                    if (!apply_cfg4(u2_rx_buf)) Motor_OnLine(u2_rx_buf);')


def cyd_web(s):
    if 'TOOL03_AEB_F103_ACK' not in s:
        raise ValueError('CYD Tool 03 AEB step 3 patch is required')
    return between(s, '/* Configuration changes are applied', 'static esp_err_t signal_handler(',
                   (HERE/'cyd_features.c').read_text(encoding='utf-8'))


def header(s):
    s = once(s, 'void gateway_web_aeb_ack(bool value);',
             'void gateway_web_feature_ack(uint32_t nonce, uint8_t mask);')
    return once(s, 'void gateway_web_request_aeb(bool value);',
                'void gateway_web_request_feature(unsigned index, bool value);')


def cyd_uart(s):
    c = PARSER + r'''
static bool receive_cfg4(const char *line)
{
    if (strlen(line) != 19 || strncmp(line, "ACK:CFG4:", 9) || line[17] != ':')
        return false;
    uint32_t nonce, mask;
    if (!cfg4_hex(line+9, 8, &nonce) || !cfg4_hex(line+18, 1, &mask))
        return false;
    gateway_web_feature_ack(nonce, (uint8_t)mask);
    return true;
}
'''
    s = once(s, 'static void rx_task(void *arg)', c + '\nstatic void rx_task(void *arg)')
    if '++aeb_acks;' in s:
        return between(s, '                } else if (!strcmp(line, "ACK:AEB:ON"))',
                       '                } else {\n                    gateway_state_on_line(line);',
                       '                } else if (receive_cfg4(line)) {\n                    ++aeb_acks;\n')
    return between(s, '                    else if (!strcmp(line,"ACK:AEB:ON"))',
                   '                    else gateway_state_on_line(line);',
                   '                    else if (receive_cfg4(line)) {}\n')


def vars_code(s):
    for feature in ('fcw', 'ldw', 'lka'):
        pat = rf'^void set_var_adas_{feature}\(bool value\)[ \t]*\{{(?:[^\n{{}}]*\}}|[^\n]*\n[\s\S]*?^\}})'
        s, count = re.subn(pat, f'void set_var_adas_{feature}(bool value) {{ s_adas_{feature} = value; }}',
                           s, flags=re.M)
        if count != 1:
            raise ValueError(f'Unexpected CYD setter: {feature}')
    return once(s, 'static bool s_adas_lka = true;', 'static bool s_adas_lka = false;')


def screen(s):
    s = once(s, 'gateway_web_request_aeb(value);', 'gateway_web_request_feature(2, value);')
    for name, index in ((52, 3), (56, 1), (60, 4)):
        s = once(s, f'assignBooleanProperty(flowState, {name}, 3, value, "Failed to assign Checked state");',
                 f'gateway_web_request_feature({index}, value);')
    return s


WEB = r'''
let webPairing="";
async function webFeature(k) {
 if(auxBusy||auxPending||!auxReady||!auxFeatureKnown)return;
 const key=webPairing||window.prompt("Nhap ma ghep noi ADAS");
 if(!key)return;
 auxBusy=true;++auxEpoch;auxControls();
 try{
  const d=await auxRequest("/api/car/adas");
  if(!d.aeb_confirmed||d.pending||d.features_protocol!==1)throw Error("F103 chua san sang");
  const bytes=crypto.getRandomValues(new Uint8Array(8));
  const id=Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
  await auxRequest("/api/car/adas",{feature:k.toLowerCase(),
   value:!d[k.toLowerCase()],boot:d.boot,revision:d.revision,id},key);
  webPairing=key;
  auxNote("Cho F103 xac nhan");
 }catch(e){if(e.message==="HTTP 403")webPairing="";auxNote(String(e.message||e))}
 finally{auxBusy=false;auxControls();void auxRead()}
}
'''


def html(s):
    s = once(s, 'async function auxRequest(url,body){', 'async function auxRequest(url,body,key){')
    s = once(s, 'opt.body=JSON.stringify(body)}', 'opt.body=JSON.stringify(body);if(key)opt.headers[\\"X-ADAS-Key\\"]=key}')
    s = once(s, 'function auxApply(d){', 'let auxFeatureKnown=false;\\n"\n"function auxApply(d){')
    s = once(s, ' auxPending=d.pending===true;', ' auxFeatureKnown=d.aeb_confirmed===true;auxPending=d.pending===true;')
    line = re.compile(r'(?m)^" document\.querySelectorAll\(\\?"\[data-feature\]\\?"\)\.forEach\(b=>b\.disabled=.*$')
    fresh = ' document.querySelectorAll("[data-feature]").forEach(b=>b.disabled=!demo&&(!auxReady||!auxFeatureKnown||!auxECU||auxBusy||auxPending));\n'
    s, n = line.subn(lambda _: json.dumps(fresh, ensure_ascii=False), s)
    if n != 1:
        raise ValueError('Unexpected feature button layout')
    s = once(s, '  else if(!auxPending)void auxChange(\\"/api/car/adas\\",{feature:k.toLowerCase(),value:!features[k]});',
             '  else void webFeature(k);')
    marker = '"document.querySelectorAll(\\"[data-feature]\\").forEach(b=>{'
    i = s.index(marker)
    return s[:i] + ''.join(json.dumps(line, ensure_ascii=False)+'\n' for line in WEB.splitlines(keepends=True)) + s[i:]


def core(s):
    s = once(s, "status.get('aeb_protocol') == 1 or status.get('protocol') == VERSION",
             "status.get('features_protocol') == 1 or status.get('aeb_protocol') == 1\n             or status.get('protocol') == VERSION")
    start = s.index('\ndef exchange(')
    s = s[:start] + """
def can_sync_feature(status, key):
    if status.get('features_protocol') == 1:
        return has_aeb_ack(status)
    if key == 'aeb':
        return has_aeb_ack(status)
    return status.get('protocol') == VERSION

""" + s[start:]
    s = once(s, "if feature == 'aeb' and not has_aeb_ack(s):",
             "if not can_sync_feature(s, feature):")
    s = once(s, "if ((feature != 'aeb' and s.get('protocol') != VERSION)\n                or not s.get('ready') or not 0 <= now - self.stamp <= .8):",
             "if not s.get('ready') or not 0 <= now - self.stamp <= .8:")
    s = once(s, "and (p['feature'] != 'aeb' or has_aeb_ack(status)))",
             "and (p['feature'] != 'aeb' and status.get('features_protocol') != 1\n                            or has_aeb_ack(status)))")
    s = once(s, "            if applied and p['feature'] == 'lka':",
             "            if applied and p['feature'] == 'lka' and status.get('protocol') == VERSION:")
    return once(s, "deadline=now + 1.6", "deadline=now + 3.2")


def sync_ui(s):
    s = once(s, 'from adas_core.settings import has_aeb_ack',
             'from adas_core.settings import can_sync_feature')
    s = once(s, "if key == 'aeb' and self.feed is not None and not has_aeb_ack(data.get('settings', {})):",
             "if self.feed is not None and not can_sync_feature(data.get('settings', {}), key):")
    return once(s, "(has_aeb_ack(settings) if key == 'aeb' else settings.get('protocol') == 2)",
                "can_sync_feature(settings, key)")


def operation(s):
    s = once(s, 'from .settings import has_aeb_ack', 'from .settings import can_sync_feature')
    s = once(s, "if key == 'aeb' and not has_aeb_ack(status):",
             "if not can_sync_feature(status, key):")
    s = once(s, "if key == 'aeb' and not has_aeb_ack(s):",
             "if not can_sync_feature(s, key):")
    return once(s, "has_aeb_ack(s) if key == 'aeb' else s.get('protocol') == 2",
                "can_sync_feature(s, key)")


def apply(root):
    cy = 'firmware/ESP32_CYD/'
    paths = [
        ('firmware/ADAS/Core/Src/stm32f1xx_it.c', f103),
        (cy+'main/gateway_web.c', cyd_web), (cy+'include/gateway_web.h', header),
        (cy+'main/gateway_uart.c', cyd_uart), (cy+'main/ui/vars.c', vars_code),
        (cy+'main/ui/screens.c', screen), (cy+'main/gateway_index_html.h', html),
        ('1_bat_tool/adas_core/settings.py', core)]
    launcher = (root/'1_bat_tool/03_GIAM_SAT_TICH_HOP.bat').read_text(encoding='utf-8-sig')
    if 'tool02_lo_trinh.giam_sat' in launcher:
        paths.append(('1_bat_tool/tool02_lo_trinh/cyd_sync_ui.py', sync_ui))
    elif 'adas_core.operation' in launcher:
        paths.append(('1_bat_tool/adas_core/operation.py', operation))
    else:
        raise ValueError('Unsupported Tool 03 launcher')
    updates = {}
    for name, change in paths:
        p = root/name
        raw = p.read_bytes()
        enc = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8'
        source = raw.decode(enc).replace('\r\n', '\n')
        if MARK in source:
            continue
        updated = change(source)
        updated += f'\n# {MARK}\n' if p.suffix == '.py' else f'\n/* {MARK} */\n'
        if p.suffix == '.py':
            ast.parse(updated, filename=name)
        if b'\r\n' in raw:
            updated = updated.replace('\n', '\r\n')
        updates[p] = updated.encode(enc)
    if not updates:
        print('ADAS features already synced.')
        return
    backup = root/'saoluu'/datetime.now().strftime('ADAS_4_Features_%Y%m%d_%H%M%S_%f')
    for p in updates:
        dest = backup/p.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        copy2(p, dest)
    written = []
    try:
        for p, data in updates.items():
            temp = p.with_suffix('.features.tmp')
            try:
                temp.write_bytes(data)
                temp.replace(p)
            finally:
                temp.unlink(missing_ok=True)
            written.append(p)
    except OSError:
        for p in written:
            copy2(backup/p.relative_to(root), p)
        raise
    print(f'Updated ADAS feature synchronization. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    try:
        apply(args.root.resolve())
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f'Update failed: {error}\n')
