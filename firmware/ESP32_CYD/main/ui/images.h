#ifndef EEZ_LVGL_UI_IMAGES_H
#define EEZ_LVGL_UI_IMAGES_H

#include <lvgl.h>

#ifdef __cplusplus
extern "C" {
#endif

extern const lv_img_dsc_t img_car;
extern const lv_img_dsc_t img_wifi_off;
extern const lv_img_dsc_t img_wifi_weak;
extern const lv_img_dsc_t img_wifi_medium;
extern const lv_img_dsc_t img_wifi_strong;
extern const lv_img_dsc_t img_warning_icon;
extern const lv_img_dsc_t img_car_rear;
extern const lv_img_dsc_t img_car_top;
extern const lv_img_dsc_t img_ecu;
extern const lv_img_dsc_t img_wi_fi;
extern const lv_img_dsc_t img_camera;
extern const lv_img_dsc_t img_web;
extern const lv_img_dsc_t img____s_ng___brightness;
extern const lv_img_dsc_t img_th__c_ng___manual;
extern const lv_img_dsc_t img_t____ng___auto;
extern const lv_img_dsc_t img_icon_sun;
extern const lv_img_dsc_t img_icon_auto;
extern const lv_img_dsc_t img_icon_manual;

#ifndef EXT_IMG_DESC_T
#define EXT_IMG_DESC_T
typedef struct _ext_img_desc_t {
    const char *name;
    const lv_img_dsc_t *img_dsc;
} ext_img_desc_t;
#endif

extern const ext_img_desc_t images[18];

#ifdef __cplusplus
}
#endif

#endif /*EEZ_LVGL_UI_IMAGES_H*/