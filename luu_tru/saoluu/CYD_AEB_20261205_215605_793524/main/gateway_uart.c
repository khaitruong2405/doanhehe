#include "gateway_uart.h"
#include "voice_manager.h"
#include "gateway_state.h"
#include "gateway_http.h"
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
static void rx_task(void *arg) {
    (void)arg;
    uint8_t rx[128];
    char line[96];
    size_t used=0;
    bool discard=false, last_online=false;
    uint32_t bytes=0, lamp_frames=0, dropped_lines=0;
    TickType_t last_ping=xTaskGetTickCount(), last_diag=last_ping;
    while (1) {
        if ((TickType_t)(xTaskGetTickCount()-last_ping)>=pdMS_TO_TICKS(1000)) {
            last_ping=xTaskGetTickCount();
            gateway_uart_send("PING:CYD\n");
        }
        int count=uart_read_bytes(PORT,rx,sizeof(rx),pdMS_TO_TICKS(10));
        if(count>0)bytes+=(uint32_t)count;
        for(int i=0;i<count;i++){
            unsigned char c=rx[i];
            if(c=='\n'||c=='\r'){
                if(discard){discard=false;used=0;continue;}
                if(used){
                    line[used]=0;
                    if(voice_lamp_line(line))lamp_frames++;
                    else gateway_state_on_line(line);
                    used=0;
                }
            }else if(!discard){
                if(c>=32&&c<=126&&used<sizeof(line)-1)line[used++]=(char)c;
                else{discard=true;used=0;dropped_lines++;}
            }
        }
        gateway_snapshot_t snap;gateway_state_snapshot(&snap);
        TickType_t t=xTaskGetTickCount();
        if(snap.ecu_online!=last_online || (TickType_t)(t-last_diag)>=pdMS_TO_TICKS(2000)){
            last_diag=t;last_online=snap.ecu_online;
            uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
            uint32_t age=snap.last_heartbeat_ms?now-snap.last_heartbeat_ms:UINT32_MAX;
            char mode;uint8_t mask;
            bool lamp_ok=voice_lamp_snapshot(&mode,&mask);
            ESP_LOGI(TAG,"LINK online=%d age_ms=%lu rx_bytes=%lu telemetry=%lu bad=%lu lamp_lines=%lu lamp_fresh=%d mode=%c mask=%u dropped=%lu stack_hwm=%u",
                snap.ecu_online,(unsigned long)age,(unsigned long)bytes,(unsigned long)snap.rx_frames,
                (unsigned long)snap.invalid_frames,(unsigned long)lamp_frames,lamp_ok,mode,(unsigned)mask,
                (unsigned long)dropped_lines,(unsigned)uxTaskGetStackHighWaterMark(NULL));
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
    if (!tx_lock) return 0;
    xSemaphoreTake(tx_lock,portMAX_DELAY);
    int written=0,l=0,r=0;
    if (!get_var_is_mode_manual() && epoch==gateway_auto_epoch_get() && gateway_lane_command_get(&l,&r)) {
        char cmd[48];snprintf(cmd,sizeof(cmd),"M:%d,%d\n",left,right);
        written=uart_send_locked(cmd);
    }
    xSemaphoreGive(tx_lock);return written;
}
