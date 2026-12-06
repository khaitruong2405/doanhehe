#include "vars.h"
#include "gateway_wifi.h"
#include "gateway_http.h"
#include <string.h>

static bool s_is_tab_home = true;
static bool s_is_tab_adas = false;
static bool s_is_tab_conn = false;
static bool s_is_tab_sys = false;

static const char *s_adas_alert_messages[9] = {
    "",
    "Hệ thống hoạt động bình thường",
    "Phát hiện vật cản phía trước",
    "Phát hiện vật cản bên phải",
    "Phát hiện vật cản bên trái",
    "Cảnh báo! Khoảng cách quá gần",
    "Cảnh báo lệch làn trái",
    "Cảnh báo lệch làn phải",
    "Lỗi cảm biến - kiểm tra hệ thống"
};

static char s_alert_text[128] = "Hệ thống hoạt động bình thường";
static int32_t s_alert_level = 0;
static int32_t s_alert_id = 1;
static int32_t s_obstacle_dist = 5;

static bool s_adas_aeb = true;
static bool s_adas_ldw = true;
static bool s_adas_fcw = true;
static bool s_adas_lka = true;

static char s_conn_ecu[32] = "--";
static char s_conn_wifi[32] = "--";
static char s_conn_cam[32] = "--";
static char s_conn_web[32] = "--";

static int32_t s_brightness = 70;
static bool s_is_mode_auto = false;
static bool s_is_mode_manual = true;
static int32_t s_conn_page = 0;

// Tab variables
bool get_var_is_tab_home() { return s_is_tab_home; }
void set_var_is_tab_home(bool value) { s_is_tab_home = value; }

bool get_var_is_tab_adas() { return s_is_tab_adas; }
void set_var_is_tab_adas(bool value) { s_is_tab_adas = value; }

bool get_var_is_tab_conn() { return s_is_tab_conn; }
void set_var_is_tab_conn(bool value) { s_is_tab_conn = value; }

bool get_var_is_tab_sys() { return s_is_tab_sys; }
void set_var_is_tab_sys(bool value) { s_is_tab_sys = value; }

// Alert variables
const char *get_var_alert_text() { return s_alert_text; }
void set_var_alert_text(const char *value) {
    if (value) {
        strncpy(s_alert_text, value, sizeof(s_alert_text) - 1);
        s_alert_text[sizeof(s_alert_text) - 1] = '\0';
    }
}

int32_t get_var_alert_level() { return s_alert_level; }
void set_var_alert_level(int32_t value) { s_alert_level = value; }

void set_var_alert_by_id(int32_t alert_id) {
    if (alert_id >= 1 && alert_id <= 8) {
        s_alert_id = alert_id;
        set_var_alert_text(s_adas_alert_messages[alert_id]);
        set_var_alert_level(alert_id == 1 ? 0 : 1);
    }
}

int32_t get_var_alert_id(void) {
    return s_alert_id;
}

const char *get_var_alert_string_by_id(int32_t alert_id) {
    if (alert_id >= 1 && alert_id <= 8) {
        return s_adas_alert_messages[alert_id];
    }
    return s_adas_alert_messages[1];
}

int32_t get_var_obstacle_dist() { return s_obstacle_dist; }
void set_var_obstacle_dist(int32_t value) { s_obstacle_dist = value; }

// ADAS toggles
bool get_var_adas_aeb() { return s_adas_aeb; }
void set_var_adas_aeb(bool value) {
    if (value && !s_adas_fcw) {
        s_adas_fcw = true; // Bat AEB thi tu dong bat FCW
    }
    s_adas_aeb = value;
}

bool get_var_adas_ldw() { return s_adas_ldw; }
void set_var_adas_ldw(bool value) {
    s_adas_ldw = value;
    if (!value) {
        s_adas_lka = false; // Tat LDW thi tu dong tat LKA
    }
}

bool get_var_adas_fcw() { return s_adas_fcw; }
void set_var_adas_fcw(bool value) {
    s_adas_fcw = value;
    if (!value) {
        s_adas_aeb = false; // Tat FCW thi tu dong tat AEB
    }
}

bool get_var_adas_lka() { return s_adas_lka; }
void set_var_adas_lka(bool value) {
    if (value && !s_adas_ldw) {
        s_adas_ldw = true; // Bat LKA thi tu dong bat LDW
    }
    s_adas_lka = value;
}

// Connection status
const char *get_var_conn_ecu_status() { return s_conn_ecu; }
void set_var_conn_ecu_status(const char *value) {
    if (value) {
        strncpy(s_conn_ecu, value, sizeof(s_conn_ecu) - 1);
        s_conn_ecu[sizeof(s_conn_ecu) - 1] = '\0';
    }
}

const char *get_var_conn_wifi_status() { return s_conn_wifi; }
void set_var_conn_wifi_status(const char *value) {
    if (value) {
        strncpy(s_conn_wifi, value, sizeof(s_conn_wifi) - 1);
        s_conn_wifi[sizeof(s_conn_wifi) - 1] = '\0';
    }
}

const char *get_var_conn_cam_status() { return s_conn_cam; }
void set_var_conn_cam_status(const char *value) {
    if (value) {
        strncpy(s_conn_cam, value, sizeof(s_conn_cam) - 1);
        s_conn_cam[sizeof(s_conn_cam) - 1] = '\0';
    }
}

const char *get_var_conn_web_status() { return s_conn_web; }
void set_var_conn_web_status(const char *value) {
    if (value) {
        strncpy(s_conn_web, value, sizeof(s_conn_web) - 1);
        s_conn_web[sizeof(s_conn_web) - 1] = '\0';
    }
}

// System settings
int32_t get_var_brightness() { return s_brightness; }
void set_var_brightness(int32_t value) { s_brightness = value; }

bool get_var_is_mode_auto() { return s_is_mode_auto; }
void set_var_is_mode_auto(bool value) {
    s_is_mode_auto=value;
    s_is_mode_manual=!value;
    gateway_drive_mode_changed(!value);
    gateway_wifi_set_ap_enabled(true);
}

bool get_var_is_mode_manual() { return s_is_mode_manual; }
void set_var_is_mode_manual(bool value) {
    s_is_mode_manual=value;
    s_is_mode_auto=!value;
    gateway_drive_mode_changed(value);
    gateway_wifi_set_ap_enabled(true);
}

int32_t get_var_conn_page() { return s_conn_page; }
void set_var_conn_page(int32_t value) { s_conn_page = value; }
