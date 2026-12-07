#include "gateway_uart.h"
#include "voice_manager.h"
#include "gateway_state.h"
#include "gateway_http.h"
#include "gateway_web.h"
#include "ui/vars.h"
#include "driver/uart.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include <stdio.h>
#include <string.h>

static SemaphoreHandle_t tx_lock;

volatile int g_last_manual_left = 0;
volatile int g_last_manual_right = 0;
volatile uint32_t g_last_cmd_id = 0;
volatile uint32_t g_last_cmd_ts_ms = 0;
volatile bool g_last_cmd_valid = false;

#define PORT UART_NUM_2
#define PIN_TX 22
#define PIN_RX 27
#define BAUD 115200
static const char *TAG = "GW_UART";
typedef struct {
    char line[160];
    size_t used;
    bool discard;
    uint32_t dropped;
} uart_rx_line_t;

static bool uart_rx_line_push(uart_rx_line_t *frame, uint8_t byte)
{
    if (byte == '\r' || byte == '\n') {
        bool complete = !frame->discard && frame->used != 0;
        if (complete) frame->line[frame->used] = '\0';
        frame->used = 0;
        frame->discard = false;
        return complete;
    }

    if (frame->discard) return false;
    if (byte < 32 || byte > 126 || frame->used >= sizeof(frame->line) - 1) {
        frame->used = 0;
        frame->discard = true;
        ++frame->dropped;
    } else {
        frame->line[frame->used++] = (char)byte;
    }
    return false;
}

static void uart_rx_line_idle(uart_rx_line_t *frame)
{
    if (frame->used) ++frame->dropped;
    frame->used = 0;
    frame->discard = false;
}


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

static void rx_task(void *arg)
{
    (void)arg;
    uint8_t rx[128];
    uart_rx_line_t frame = {0};
    bool last_online = false;
    uint32_t bytes = 0, lamp_frames = 0, ping_failed = 0, aeb_acks = 0;
    unsigned hex_logs = 0, line_logs = 0;
    TickType_t last_ping = xTaskGetTickCount();
    TickType_t last_diag = last_ping, last_rx = last_ping, last_hex = last_ping;
    while (1) {
        TickType_t now = xTaskGetTickCount();
        if ((TickType_t)(now - last_ping) >= pdMS_TO_TICKS(1000)) {
            last_ping = now;
            static const char ping[] = "PING:CYD\n";
            if (gateway_uart_send(ping) != (int)(sizeof(ping) - 1)) {
                ++ping_failed;
            }
        }

        int count = uart_read_bytes(PORT, rx, sizeof(rx), pdMS_TO_TICKS(10));
        now = xTaskGetTickCount();
        /* Drop an unfinished line after a gap; never interpret it as an ACK. */
        if ((frame.used || frame.discard) &&
            (TickType_t)(now - last_rx) >= pdMS_TO_TICKS(50)) {
            uart_rx_line_idle(&frame);
        }

        if (count > 0) {
            last_rx = now;
            bytes += (uint32_t)count;
            if (!last_online && hex_logs < 20 &&
                (hex_logs == 0 || (TickType_t)(now - last_hex) >= pdMS_TO_TICKS(500))) {
                char hex[16 * 3 + 1];
                int shown = count < 16 ? count : 16;
                for (int j = 0; j < shown; ++j) {
                    snprintf(hex + j * 3, 4, "%02X ", (unsigned)rx[j]);
                }
                ESP_LOGI(TAG, "UART RX HEX (%d): %s", count, hex);
                last_hex = now;
                ++hex_logs;
            }
            for (int i = 0; i < count; ++i) {
                if (!uart_rx_line_push(&frame, rx[i])) continue;
                const char *line = frame.line;
                if (!last_online && line_logs < 12) {
                    ESP_LOGI(TAG, "UART RX LINE: [%s]", line);
                    ++line_logs;
                }
                if (voice_lamp_line(line)) {
                    ++lamp_frames;
                } else if (receive_cfg4(line)) {
                    ++aeb_acks;
                } else {
                    gateway_state_on_line(line);
                }
            }
        }

        gateway_snapshot_t snap;
        gateway_state_snapshot(&snap);
        if (snap.ecu_online != last_online ||
            (TickType_t)(now - last_diag) >= pdMS_TO_TICKS(2000)) {
            if (last_online && !snap.ecu_online) {
                hex_logs = 0;
                line_logs = 0;
            }
            last_diag = now;
            last_online = snap.ecu_online;
            uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
            uint32_t age = snap.last_heartbeat_ms ?
                now_ms - snap.last_heartbeat_ms : UINT32_MAX;
            char mode = 'O';
            uint8_t mask = 0;
            bool lamp_ok = voice_lamp_snapshot(&mode, &mask);
            ESP_LOGI(TAG, "LINK online=%d age_ms=%lu rx_bytes=%lu telemetry=%lu bad=%lu "
                          "lamp_lines=%lu lamp_fresh=%d mode=%c mask=%u dropped=%lu "
                          "ping_failed=%lu aeb_acks=%lu",
                snap.ecu_online, (unsigned long)age, (unsigned long)bytes,
                (unsigned long)snap.rx_frames, (unsigned long)snap.invalid_frames,
                (unsigned long)lamp_frames, lamp_ok, mode, (unsigned)mask,
                (unsigned long)frame.dropped, (unsigned long)ping_failed,
                (unsigned long)aeb_acks);
        }
    }
}

esp_err_t gateway_uart_start(void) {
    tx_lock=xSemaphoreCreateMutex();
    if (!tx_lock) return ESP_ERR_NO_MEM;
    uart_config_t cfg = {
        .baud_rate = BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    esp_err_t e = uart_driver_install(PORT, 2048, 0, 0, NULL, 0);
    if (e != ESP_OK) return e;
    e = uart_param_config(PORT, &cfg);
    if (e != ESP_OK) return e;
    e = uart_set_pin(PORT, PIN_TX, PIN_RX, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    if (e != ESP_OK) return e;
    if (xTaskCreatePinnedToCore(rx_task, "gateway_rx", 5120, NULL, 3, NULL, 0) != pdPASS) return ESP_ERR_NO_MEM;
    ESP_LOGI(TAG, "UART2 ready: GPIO22 TX, GPIO27 RX, 115200 8N1");
    return ESP_OK;
}

static int uart_send_locked(const char *cmd) {
    if (!cmd || !*cmd) return 0;
    int ml = 0, mr = 0;
    if (sscanf(cmd, "M:%d,%d", &ml, &mr) == 2) {
        g_last_manual_left = ml;
        g_last_manual_right = mr;
        g_last_cmd_id++;
        g_last_cmd_ts_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_last_cmd_valid = true;
    } else if (strncmp(cmd, "STOP", 4) == 0) {
        g_last_manual_left = 0;
        g_last_manual_right = 0;
        g_last_cmd_id++;
        g_last_cmd_ts_ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
        g_last_cmd_valid = true;
    }
    int len = strlen(cmd);
    int written = uart_write_bytes(PORT, cmd, len);
    if (written > 0) {
        gateway_state_note_tx();
    }
    return written;
}


int gateway_uart_send(const char *cmd) {
    if (!tx_lock) return 0;
    xSemaphoreTake(tx_lock,portMAX_DELAY);
    int written=uart_send_locked(cmd);
    xSemaphoreGive(tx_lock);return written;
}
int gateway_uart_send_auto(int left,int right,uint32_t epoch) {
    /* Re-read the current pair under the TX lock, not the caller's snapshot. */
    (void)left; (void)right;
    if (!tx_lock) return 0;
    xSemaphoreTake(tx_lock,portMAX_DELAY);
    int written=0,l=0,r=0;
    if (!get_var_is_mode_manual() && epoch==gateway_auto_epoch_get() && gateway_lane_command_get(&l,&r)) {
        char cmd[48];snprintf(cmd,sizeof(cmd),"M:%d,%d\n",l,r);
        written=uart_send_locked(cmd);
    }
    xSemaphoreGive(tx_lock);return written;
}

/* ADAS_FEATURE_SYNC_V1 */
