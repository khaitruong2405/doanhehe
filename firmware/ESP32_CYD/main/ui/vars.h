#ifndef EEZ_LVGL_UI_VARS_H
#define EEZ_LVGL_UI_VARS_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

// enum declarations

// Flow global variables

enum FlowGlobalVariables {
    FLOW_GLOBAL_VARIABLE_NONE
};

// Native global variables

extern bool get_var_is_tab_home();
extern void set_var_is_tab_home(bool value);
extern bool get_var_is_tab_adas();
extern void set_var_is_tab_adas(bool value);
extern bool get_var_is_tab_conn();
extern void set_var_is_tab_conn(bool value);
extern bool get_var_is_tab_sys();
extern void set_var_is_tab_sys(bool value);
extern const char *get_var_alert_text();
extern void set_var_alert_text(const char *value);
extern int32_t get_var_alert_level();
extern void set_var_alert_level(int32_t value);
extern void set_var_alert_by_id(int32_t alert_id);
extern int32_t get_var_alert_id(void);
extern const char *get_var_alert_string_by_id(int32_t alert_id);
extern int32_t get_var_obstacle_dist();
extern void set_var_obstacle_dist(int32_t value);
extern bool get_var_adas_aeb();
extern void set_var_adas_aeb(bool value);
extern bool get_var_adas_ldw();
extern void set_var_adas_ldw(bool value);
extern bool get_var_adas_fcw();
extern void set_var_adas_fcw(bool value);
extern bool get_var_adas_lka();
extern void set_var_adas_lka(bool value);
extern const char *get_var_conn_ecu_status();
extern void set_var_conn_ecu_status(const char *value);
extern const char *get_var_conn_wifi_status();
extern void set_var_conn_wifi_status(const char *value);
extern const char *get_var_conn_cam_status();
extern void set_var_conn_cam_status(const char *value);
extern const char *get_var_conn_web_status();
extern void set_var_conn_web_status(const char *value);
extern int32_t get_var_brightness();
extern void set_var_brightness(int32_t value);
extern bool get_var_is_mode_auto();
extern void set_var_is_mode_auto(bool value);
extern bool get_var_is_mode_manual();
extern void set_var_is_mode_manual(bool value);
extern int32_t get_var_conn_page();
extern void set_var_conn_page(int32_t value);

#ifdef __cplusplus
}
#endif

#endif /*EEZ_LVGL_UI_VARS_H*/