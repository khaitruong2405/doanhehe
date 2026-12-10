#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "lvgl.h"
#include "touch_xpt2046.h"
#include "gateway_display.h"
#include "gateway_state.h"
#include "gateway_uart.h"
#include "gateway_wifi.h"
#include "gateway_http.h"
#include "gateway_blynk.h"
#include "ui.h"
#include "screens.h"
#include "images.h"
#include "vars.h"
#include <time.h>
#include <sys/time.h>
#include <stdio.h>

static const char *TAG="GATEWAY";

static void lv_tick(void *arg) {
    (void)arg;
    lv_tick_inc(2);
}

static void update_wifi_status_ui(void) {
    static uint32_t s_last_wifi_check = 0;
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000ULL);
    if (now - s_last_wifi_check < 500) {
        return; // kiem tra moi 500ms
    }
    s_last_wifi_check = now;

    if (!objects.wifi_icon) return;

    bool connected = gateway_wifi_connected();
    const lv_img_dsc_t *target_img = &img_wifi_off;
    char ip[32] = "--";
    char ssid[32] = "--";
    int rssi = 0;

    if (connected) {
        gateway_wifi_get_info(ip, sizeof(ip), ssid, sizeof(ssid), &rssi);
        // Nguong tin hieu Wi-Fi RSSI (dBm):
        // >= -60 dBm: Tín hiệu mạnh (Cyan 3 vạch)
        // >= -75 dBm: Tín hiệu trung bình (Vàng 2 vạch)
        // < -75 dBm:  Tín hiệu yếu (Cam/Đỏ 1 vạch)
        if (rssi >= -60 || rssi == 0) {
            target_img = &img_wifi_strong;
        } else if (rssi >= -75) {
            target_img = &img_wifi_medium;
        } else {
            target_img = &img_wifi_weak;
        }
    }

    static const lv_img_dsc_t *s_cur_wifi_img = NULL;
    if (s_cur_wifi_img != target_img) {
        lv_image_set_src(objects.wifi_icon, target_img);
        s_cur_wifi_img = target_img;
        ESP_LOGI(TAG, "Wi-Fi Icon updated: %s (RSSI: %d dBm)",
                 connected ? (rssi >= -60 ? "STRONG" : (rssi >= -75 ? "MEDIUM" : "WEAK")) : "OFF",
                 rssi);
    }

    // Cap nhat text trang thai tab CONNECT
    set_var_conn_wifi_status(connected ? "Đã kết nối" : "Chưa kết nối");

    // Cap nhat trang thai Camera va Web server tu HTTP snapshot
    gateway_http_status_t http_snap;
    gateway_http_snapshot(&http_snap);
    bool cam_ok = http_snap.camera_online;
    bool web_ok = http_snap.server_online;
    set_var_conn_cam_status(cam_ok ? "Đã kết nối" : "Chưa kết nối");
    bool is_manual = get_var_is_mode_manual();
    set_var_conn_web_status(is_manual ? "Đã bật website" : "Tự động (Đã tắt)");
// Cap nhat cac label trong the chi tiet card_camera_detail
    if (objects.obj33) {
        lv_label_set_text(objects.obj33, cam_ok ? "Đã kết nối" : "Chưa kết nối");
    }
    if (objects.obj37) {
        if (cam_ok && http_snap.camera_fps > 0.0f) {
            lv_label_set_text_fmt(objects.obj37, "%d", (int)(http_snap.camera_fps + 0.5f));
        } else {
            lv_label_set_text(objects.obj37, "--");
        }
    }
    if (objects.obj39) {
        lv_label_set_text(objects.obj39, cam_ok ? "Đang phát" : "Mất luồng");
    }

    // Cap nhat cac label trong the chi tiet card_web_detail
    if (objects.obj45) {
        if (is_manual) {
            lv_label_set_text(objects.obj45, "Đang lái thủ công");
            lv_obj_set_style_text_color(objects.obj45, lv_color_hex(0x00e5ff), LV_PART_MAIN | LV_STATE_DEFAULT);
        } else {
            lv_label_set_text(objects.obj45, "Chế độ tự động");
            lv_obj_set_style_text_color(objects.obj45, lv_color_hex(0x64748b), LV_PART_MAIN | LV_STATE_DEFAULT);
        }
        if (objects.obj47) lv_label_set_text(objects.obj47, "esp32_control");
        if (objects.obj49) lv_label_set_text(objects.obj49, "192.168.4.1");
        if (objects.obj50) lv_label_set_text(objects.obj50, "Mật khẩu Wi-Fi");
        if (objects.obj51) lv_label_set_text(objects.obj51, "12345678");
    }

    // Cap nhat cac label trong the chi tiet card_wifi_detail
    if (objects.obj21) {
        lv_label_set_text(objects.obj21, connected ? ssid : "--");
    }
    if (objects.obj23) {
        lv_label_set_text(objects.obj23, connected ? "Đã kết nối" : "Chưa kết nối");
    }
    if (objects.obj25) {
        lv_label_set_text(objects.obj25, connected ? ip : "--");
    }
    if (objects.obj27) {
        if (connected && rssi != 0) {
            lv_label_set_text_fmt(objects.obj27, "%d dBm", rssi);
        } else {
            lv_label_set_text(objects.obj27, "--");
        }
    }
}

static void update_telemetry_ui(void) {
    static uint32_t s_last_telemetry_check = 0;
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000ULL);
    if (now - s_last_telemetry_check < 100) {
        return;
    }
    s_last_telemetry_check = now;

    gateway_snapshot_t snap;
    gateway_state_snapshot(&snap);

    set_var_conn_ecu_status(snap.ecu_online ? "Đã kết nối" : "Mất kết nối");

    if (objects.obj9) {
        lv_label_set_text(objects.obj9, snap.ecu_online ? "Đã kết nối" : "Mất kết nối");
        lv_obj_set_style_text_color(objects.obj9, snap.ecu_online ? lv_color_hex(0x00e5ff) : lv_color_hex(0xff3b30), LV_PART_MAIN | LV_STATE_DEFAULT);
    }
    if (objects.obj8) {
        lv_obj_set_style_bg_color(objects.obj8, snap.ecu_online ? lv_color_hex(0x00e5ff) : lv_color_hex(0xff3b30), LV_PART_MAIN | LV_STATE_DEFAULT);
    }
    if (objects.obj13) {
        lv_label_set_text(objects.obj13, snap.ecu_online ? "Đang nhận" : "Mất tín hiệu");
    }

    if (snap.distance_valid) {
        set_var_obstacle_dist(snap.distance_cm / 100);
    }

    int aid = 1;
    int active_alert = gateway_state_get_active_alert();
    if (active_alert >= 1 && active_alert <= 8) {
        aid = active_alert;
    } else if (!snap.ecu_online && snap.rx_frames > 0) {
        aid = 8; // Mat ket noi ECU STM32
    } else if (snap.ecu_online && snap.distance_valid && snap.distance_cm <= 40) {
        aid = 5; // Canh bao! Khoang cach qua gan
    } else if (snap.ecu_online && snap.dist_fl >= 2 && snap.dist_fl <= 60) {
        aid = 4; // Phat hien vat can ben trai
    } else if (snap.ecu_online && snap.dist_fr >= 2 && snap.dist_fr <= 60) {
        aid = 3; // Phat hien vat can ben phai
    } else if (snap.ecu_online && snap.distance_valid && snap.distance_cm <= 150) {
        aid = 2; // Phat hien vat can phia truoc
    } else {
        aid = 1; // He thong hoat dong binh thuong
    }
    set_var_alert_by_id(aid);

    char custom_alert[96];
    const char *base_msg = get_var_alert_string_by_id(aid);
    if (snap.distance_valid && snap.distance_cm < 400 && aid >= 2 && aid <= 5) {
        snprintf(custom_alert, sizeof(custom_alert), "%s (%d cm)", base_msg, snap.distance_cm);
        set_var_alert_text(custom_alert);
    } else {
        set_var_alert_text(base_msg);
    }

    if (objects.alert_line_1) {
        lv_label_set_text(objects.alert_line_1, get_var_alert_text());
        if (aid == 1) {
            lv_obj_set_style_text_color(objects.alert_line_1, lv_color_hex(0x00e5ff), LV_PART_MAIN | LV_STATE_DEFAULT);
        } else if (aid == 5 || aid == 8) {
            lv_obj_set_style_text_color(objects.alert_line_1, lv_color_hex(0xff4d4f), LV_PART_MAIN | LV_STATE_DEFAULT);
        } else {
            lv_obj_set_style_text_color(objects.alert_line_1, lv_color_hex(0xffb800), LV_PART_MAIN | LV_STATE_DEFAULT);
        }
    }
    if (objects.alert_panel) {
        if (aid == 1) {
            lv_obj_set_style_bg_color(objects.alert_panel, lv_color_hex(0x182430), LV_PART_MAIN | LV_STATE_DEFAULT);
        } else if (aid == 5 || aid == 8) {
            lv_obj_set_style_bg_color(objects.alert_panel, lv_color_hex(0x400a0a), LV_PART_MAIN | LV_STATE_DEFAULT);
        } else {
            lv_obj_set_style_bg_color(objects.alert_panel, lv_color_hex(0x402800), LV_PART_MAIN | LV_STATE_DEFAULT);
        }
    }
    if (objects.obj52) {
        if (aid == 1) {
            lv_obj_add_flag(objects.obj52, LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_remove_flag(objects.obj52, LV_OBJ_FLAG_HIDDEN);
        }
    }
}

static void update_datetime_ui(void) {
    static uint32_t s_last_time_check = 0;
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000ULL);
    if (now - s_last_time_check < 1000) {
        return;
    }
    s_last_time_check = now;

    time_t now_sec;
    time(&now_sec);
    struct tm timeinfo;
    localtime_r(&now_sec, &timeinfo);
    if (timeinfo.tm_year > (2020 - 1900)) {
        char time_buf[16];
        char date_buf[16];
        snprintf(time_buf, sizeof(time_buf), "%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min);
        snprintf(date_buf, sizeof(date_buf), "%02d/%02d", timeinfo.tm_mday, timeinfo.tm_mon + 1);
        if (objects.lbl_time) lv_label_set_text(objects.lbl_time, time_buf);
        if (objects.lbl_date) lv_label_set_text(objects.lbl_date, date_buf);
    }
}

static void update_adas_config_ui(void) {
    static bool s_last_init = false;
    static bool s_prev_aeb = false;
    static bool s_prev_fcw = false;
    static bool s_prev_ldw = false;
    static bool s_prev_lka = false;

    bool cur_aeb = get_var_adas_aeb();
    bool cur_fcw = get_var_adas_fcw();
    bool cur_ldw = get_var_adas_ldw();
    bool cur_lka = get_var_adas_lka();

    if (!s_last_init || cur_aeb != s_prev_aeb || cur_fcw != s_prev_fcw ||
        cur_ldw != s_prev_ldw || cur_lka != s_prev_lka) {
        
        s_last_init = true;
        s_prev_aeb = cur_aeb;
        s_prev_fcw = cur_fcw;
        s_prev_ldw = cur_ldw;
        s_prev_lka = cur_lka;

        char uart_cmd[64];
        snprintf(uart_cmd, sizeof(uart_cmd), "CFG:AEB=%d,FCW=%d,LDW=%d,LKA=%d\n",
                 cur_aeb ? 1 : 0, cur_fcw ? 1 : 0,
                 cur_ldw ? 1 : 0, cur_lka ? 1 : 0);
        gateway_uart_send(uart_cmd);
        ESP_LOGI(TAG, "Sent to ECU: %s", uart_cmd);
    }
}

static void update_drive_mode_ui(void) {
    static bool s_last_mode_init = false;
    static bool s_prev_manual = true;

    static uint32_t last_auto_ms;
    bool cur_manual = get_var_is_mode_manual();
    uint32_t drive_now=(uint32_t)(esp_timer_get_time()/1000ULL);
    if (!s_last_mode_init) {
        set_var_is_mode_manual(true); cur_manual=true;
    }
    if (!s_last_mode_init || cur_manual != s_prev_manual) {
        s_last_mode_init = true;
        last_auto_ms = drive_now;
        s_prev_manual = cur_manual;

        if (cur_manual) {
            gateway_uart_send("ADAS:ON\nMODE:MANUAL\nSTOP\n");
            ESP_LOGW(TAG, "Drive Mode -> MANUAL");
        } else {
            gateway_uart_send("ADAS:ON\nMODE:AUTO\nSTOP\n");
            ESP_LOGI(TAG, "Drive Mode -> AUTO");
        }
    }
    if (!cur_manual && (uint32_t)(drive_now - last_auto_ms) >= 100U) {
        last_auto_ms = drive_now;
        gateway_snapshot_t link; gateway_state_snapshot(&link);
        int left = 0, right = 0;
        if (link.ecu_online && gateway_lane_command_get(&left, &right)) {
            /* Kiem tra nguong an toan truc tiep tu Radar (YOLO khong can thiep phanh/toc do):
               1. Phanh dung (STOP):
                  - Giua: 2 <= dist_fc <= 5 cm
                  - Trai: 2 <= dist_fl < 5 cm (2..4 cm)
                  - Phai: 2 <= dist_fr < 5 cm (2..4 cm)
               2. Giam toc (-25% PWM max):
                  - Giua: 2 <= dist_fc <= 15 cm
                  - Trai: 2 <= dist_fl <= 10 cm
                  - Phai: 2 <= dist_fr <= 10 cm */
            bool need_brake = false;
            bool need_slow = false;

            if ((link.dist_fc >= 2 && link.dist_fc <= 5) ||
                (link.dist_fl >= 2 && link.dist_fl < 5) ||
                (link.dist_fr >= 2 && link.dist_fr < 5)) {
                need_brake = true;
            } else if ((link.dist_fc >= 2 && link.dist_fc <= 15) ||
                       (link.dist_fl >= 2 && link.dist_fl <= 10) ||
                       (link.dist_fr >= 2 && link.dist_fr <= 10)) {
                need_slow = true;
            }

            if (need_brake && (left < 0 || right < 0)) {
                /* Chi chan khi co thanh phan tien, neu lui (left >= 0 && right >= 0) thi cho phep */
                gateway_uart_send("STOP\n");
            } else {
                if (need_slow) {
                    /* Kep xung am khong vuot qua -25% PWM (am = tien), giu nguyen xung lui */
                    if (left < -25) left = -25;
                    if (right < -25) right = -25;
                }

                /* Ap dung Steering Trim khi chay Tien trong che do Auto (left < 0 && right < 0) */
                if (left < 0 && right < 0) {
                    int trim = gateway_get_steer_trim();
                    left  -= trim;
                    right += trim;

                    /* Neu co ben vuot tran -50 (vi du left < -50), tinh tien ca 2 banh cung luong
                       de giu nguyen do chenh lech 2*trim ma van nam gon trong [-50, 0] */
                    if (left < -50) {
                        int shift = -50 - left;
                        left += shift;   // -> -50
                        right += shift;
                    }
                    if (right < -50) {
                        int shift = -50 - right;
                        right += shift;  // -> -50
                        left += shift;
                    }

                    /* Dam bao khong bi dao chieu thanh xung duong */
                    if (left > 0) left = 0;
                    if (right > 0) right = 0;
                }

                char cmd[64];
                snprintf(cmd, sizeof(cmd), "M:%d,%d\n", left, right);
                gateway_uart_send(cmd);
            }
        } else {
            gateway_uart_send("STOP\n");
        }
    }

}

static void ui_task(void *arg) {
    (void)arg;
    
    while (1) {
        update_wifi_status_ui();
        update_telemetry_ui();
        update_datetime_ui();
        update_adas_config_ui();
        update_drive_mode_ui();
        ui_tick();
        lv_timer_handler();
        vTaskDelay(pdMS_TO_TICKS(15));
    }
}

void app_main(void) {
    ESP_LOGI(TAG, "Gateway booting with LVGL 9.5 & EEZ Flow UI");
    gateway_state_init();
    gateway_display_init();
    touch_xpt2046_init();
    
    lv_init();
    gateway_display_register_lvgl();
    
    lv_indev_t *indev = lv_indev_create();
    lv_indev_set_type(indev, LV_INDEV_TYPE_POINTER);
    lv_indev_set_read_cb(indev, touch_indev_read_cb);
    
    const esp_timer_create_args_t tick_args = {
        .callback = lv_tick,
        .name = "lv_tick"
    };
    esp_timer_handle_t timer;
    ESP_ERROR_CHECK(esp_timer_create(&tick_args, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 2000));
    
    ui_init();
    
    ESP_ERROR_CHECK(gateway_uart_start());
    esp_err_t wifi_err = gateway_wifi_start();
    if (wifi_err == ESP_OK) {
        ESP_ERROR_CHECK(gateway_http_start());
        ESP_ERROR_CHECK(gateway_blynk_start());
        ESP_LOGI(TAG, "Gateway Wi-Fi/HTTP/Blynk service started");
    } else {
        ESP_LOGW(TAG, "Chay che do Offline / UART Display (khong co Wi-Fi)");
    }
    
    if (xTaskCreatePinnedToCore(ui_task, "gateway_ui", 8192, NULL, 4, NULL, 1) != pdPASS) {
        ESP_LOGE(TAG, "Cannot start LVGL task");
    }
}
