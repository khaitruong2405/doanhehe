#ifndef EEZ_LVGL_UI_SCREENS_H
#define EEZ_LVGL_UI_SCREENS_H

#include <lvgl.h>

#ifdef __cplusplus
extern "C" {
#endif

// Screens

enum ScreensEnum {
    _SCREEN_ID_FIRST = 1,
    SCREEN_ID_MAIN = 1,
    _SCREEN_ID_LAST = 1
};

typedef struct _objects_t {
    lv_obj_t *main;
    lv_obj_t *header;
    lv_obj_t *title;
    lv_obj_t *wifi_icon;
    lv_obj_t *slash_1;
    lv_obj_t *slash_2;
    lv_obj_t *header_line;
    lv_obj_t *header_line_1;
    lv_obj_t *lbl_date;
    lv_obj_t *lbl_time;
    lv_obj_t *main_content;
    lv_obj_t *bottom_nav;
    lv_obj_t *home;
    lv_obj_t *obj0;
    lv_obj_t *adas_;
    lv_obj_t *obj1;
    lv_obj_t *control;
    lv_obj_t *obj2;
    lv_obj_t *sys;
    lv_obj_t *obj3;
    lv_obj_t *vehicle_panel;
    lv_obj_t *lane_right;
    lv_obj_t *lane_left;
    lv_obj_t *alert_panel;
    lv_obj_t *alert_line_1;
    lv_obj_t *adas_panel;
    lv_obj_t *dash_left_1;
    lv_obj_t *dash_left_2;
    lv_obj_t *dash_left_3;
    lv_obj_t *dash_left_4;
    lv_obj_t *dash_left_5;
    lv_obj_t *dash_left_6;
    lv_obj_t *dash_left_7;
    lv_obj_t *dash_left_8;
    lv_obj_t *dash_right_1;
    lv_obj_t *dash_right_2;
    lv_obj_t *dash_right_3;
    lv_obj_t *dash_right_4;
    lv_obj_t *dash_right_5;
    lv_obj_t *dash_right_6;
    lv_obj_t *dash_right_7;
    lv_obj_t *dash_right_8;
    lv_obj_t *card_aeb;
    lv_obj_t *lbl_aeb;
    lv_obj_t *sw_aeb;
    lv_obj_t *sub_aeb;
    lv_obj_t *card_ldw;
    lv_obj_t *lbl_ldw;
    lv_obj_t *sw_ldw;
    lv_obj_t *sub_ldw;
    lv_obj_t *card_fcw;
    lv_obj_t *lbl_fcw;
    lv_obj_t *sw_fcw;
    lv_obj_t *sub_fcw;
    lv_obj_t *card_lka;
    lv_obj_t *lbl_lka;
    lv_obj_t *sw_lka;
    lv_obj_t *sub_lka;
    lv_obj_t *control_panel;
    lv_obj_t *item_ecu;
    lv_obj_t *lbl_t_ecu;
    lv_obj_t *lbl_s_ecu;
    lv_obj_t *val_ecu;
    lv_obj_t *item_wifi;
    lv_obj_t *lbl_t_wifi;
    lv_obj_t *lbl_s_wifi;
    lv_obj_t *val_wifi;
    lv_obj_t *item_camera;
    lv_obj_t *lbl_t_camera;
    lv_obj_t *lbl_s_camera;
    lv_obj_t *val_camera;
    lv_obj_t *item_web_control;
    lv_obj_t *lbl_t_web_control;
    lv_obj_t *lbl_s_web_control;
    lv_obj_t *val_web_control;
    lv_obj_t *card_ecu_detail;
    lv_obj_t *btn_back_ecu;
    lv_obj_t *obj4;
    lv_obj_t *obj5;
    lv_obj_t *obj6;
    lv_obj_t *obj7;
    lv_obj_t *obj8;
    lv_obj_t *obj9;
    lv_obj_t *obj10;
    lv_obj_t *obj11;
    lv_obj_t *obj12;
    lv_obj_t *obj13;
    lv_obj_t *alert_ecu_box;
    lv_obj_t *obj14;
    lv_obj_t *obj15;
    lv_obj_t *card_wifi_detail;
    lv_obj_t *btn_back_wifi;
    lv_obj_t *obj16;
    lv_obj_t *obj17;
    lv_obj_t *obj18;
    lv_obj_t *obj19;
    lv_obj_t *obj20;
    lv_obj_t *obj21;
    lv_obj_t *obj22;
    lv_obj_t *obj23;
    lv_obj_t *obj24;
    lv_obj_t *obj25;
    lv_obj_t *obj26;
    lv_obj_t *obj27;
    lv_obj_t *card_camera_detail;
    lv_obj_t *btn_back_cam;
    lv_obj_t *obj28;
    lv_obj_t *obj29;
    lv_obj_t *obj30;
    lv_obj_t *obj31;
    lv_obj_t *obj32;
    lv_obj_t *obj33;
    lv_obj_t *obj34;
    lv_obj_t *obj35;
    lv_obj_t *obj36;
    lv_obj_t *obj37;
    lv_obj_t *obj38;
    lv_obj_t *obj39;
    lv_obj_t *card_web_detail;
    lv_obj_t *btn_back_web;
    lv_obj_t *obj40;
    lv_obj_t *obj41;
    lv_obj_t *obj42;
    lv_obj_t *obj43;
    lv_obj_t *obj44;
    lv_obj_t *obj45;
    lv_obj_t *obj46;
    lv_obj_t *obj47;
    lv_obj_t *obj48;
    lv_obj_t *obj49;
    lv_obj_t *obj50;
    lv_obj_t *obj51;
    lv_obj_t *sys_panel;
    lv_obj_t *lbl_sys_title;
    lv_obj_t *img_sun;
    lv_obj_t *lbl_bright;
    lv_obj_t *lbl_bright_val;
    lv_obj_t *slider_brightness;
    lv_obj_t *lbl_mode_title;
    lv_obj_t *btn_mode_auto;
    lv_obj_t *img_auto;
    lv_obj_t *lbl_auto_title;
    lv_obj_t *lbl_auto_sub;
    lv_obj_t *btn_mode_manual;
    lv_obj_t *img_manual;
    lv_obj_t *lbl_man_title;
    lv_obj_t *lbl_man_sub;
    lv_obj_t *obj52;
    lv_obj_t *voice_open;
    lv_obj_t *voice_panel;
    lv_obj_t *voice_close;
    lv_obj_t *voice_enabled;
    lv_obj_t *voice_volume;
    lv_obj_t *voice_volume_text;
    lv_obj_t *voice_turns;
    lv_obj_t *voice_adas;
    lv_obj_t *voice_ready;
    lv_obj_t *voice_test;
} objects_t;

extern objects_t objects;

void create_screen_main();
void tick_screen_main();

void tick_screen_by_id(enum ScreensEnum screenId);
void tick_screen(int screen_index);

void create_screens();

#ifdef __cplusplus
}
#endif

#endif /*EEZ_LVGL_UI_SCREENS_H*/