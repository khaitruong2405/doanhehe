import re

with open(r'd:\1.do_an\1do_an_an_la_chay\ESP32_CYD\components\lvgl\lv_conf_template.h', 'r', encoding='utf-8') as f:
    c = f.read()

c = c.replace('#if 0 /* Set this to "1" to enable content */', '#if 1')
c = c.replace('LV_USE_STDLIB_MALLOC    LV_STDLIB_BUILTIN', 'LV_USE_STDLIB_MALLOC    LV_STDLIB_CLIB')
c = c.replace('LV_USE_STDLIB_STRING    LV_STDLIB_BUILTIN', 'LV_USE_STDLIB_STRING    LV_STDLIB_CLIB')
c = c.replace('LV_USE_STDLIB_SPRINTF   LV_STDLIB_BUILTIN', 'LV_USE_STDLIB_SPRINTF   LV_STDLIB_CLIB')

for sz in [10, 12, 14, 16, 20]:
    c = c.replace(f'#define LV_FONT_MONTSERRAT_{sz} 0', f'#define LV_FONT_MONTSERRAT_{sz} 1')

with open(r'd:\1.do_an\1do_an_an_la_chay\ESP32_CYD\components\lv_conf.h', 'w', encoding='utf-8') as f:
    f.write(c)

print('Wrote components/lv_conf.h successfully')
