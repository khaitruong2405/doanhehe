#include "gateway_display.h"
#include "lvgl.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_check.h"
#include <stdint.h>

#define TFT_MOSI 13
#define TFT_MISO 12
#define TFT_SCLK 14
#define TFT_CS 15
#define TFT_DC 2
#define TFT_BL 21
#define LCD_WIDTH 320
#define LCD_HEIGHT 240
#define BUFFER_LINES 24

static spi_device_handle_t spi_lcd;
static lv_color_t buf1[LCD_WIDTH * BUFFER_LINES];
static lv_color_t buf2[LCD_WIDTH * BUFFER_LINES];
static lv_display_t *disp = NULL;

static void cmd(uint8_t c) {
    gpio_set_level(TFT_DC, 0);
    spi_transaction_t t = {.length = 8, .tx_buffer = &c};
    ESP_ERROR_CHECK(spi_device_polling_transmit(spi_lcd, &t));
}

static void data(const uint8_t *p, int n) {
    if (n <= 0) return;
    gpio_set_level(TFT_DC, 1);
    spi_transaction_t t = {.length = n * 8, .tx_buffer = p};
    ESP_ERROR_CHECK(spi_device_polling_transmit(spi_lcd, &t));
}

void gateway_display_init(void) {
    gpio_config_t gpio = {.pin_bit_mask=(1ULL<<TFT_DC)|(1ULL<<TFT_BL),.mode=GPIO_MODE_OUTPUT};
    ESP_ERROR_CHECK(gpio_config(&gpio));
    gpio_set_level(TFT_BL, 0);
    spi_bus_config_t bus = {
        .miso_io_num=TFT_MISO,
        .mosi_io_num=TFT_MOSI,
        .sclk_io_num=TFT_SCLK,
        .quadwp_io_num=-1,
        .quadhd_io_num=-1,
        .max_transfer_sz=LCD_WIDTH*40*sizeof(lv_color_t)
    };
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));
    spi_device_interface_config_t dev={
        .clock_speed_hz=40*1000*1000,
        .mode=0,
        .spics_io_num=TFT_CS,
        .queue_size=7
    };
    ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST,&dev,&spi_lcd));
    cmd(0x01); vTaskDelay(pdMS_TO_TICKS(120));
    cmd(0x11); vTaskDelay(pdMS_TO_TICKS(120));
    uint8_t madctl=0xA0; cmd(0x36); data(&madctl, 1);
    uint8_t colmod=0x55; cmd(0x3A); data(&colmod, 1);
    cmd(0x29); vTaskDelay(pdMS_TO_TICKS(50));
    gpio_set_level(TFT_BL, 1);
}

static void flush_cb(lv_display_t *disp_drv, const lv_area_t *a, uint8_t *px_map) {
    cmd(0x2A);
    uint32_t col=((uint32_t)a->x1<<16) | (uint32_t)a->x2;
    col=__builtin_bswap32(col); data((uint8_t*)&col,4);
    cmd(0x2B);
    uint32_t row=((uint32_t)a->y1<<16) | (uint32_t)a->y2;
    row=__builtin_bswap32(row); data((uint8_t*)&row,4);
    cmd(0x2C);
    uint32_t pixels=(uint32_t)(a->x2-a->x1+1)*(uint32_t)(a->y2-a->y1+1);
    
    /* LVGL 9: Hoán vị byte RGB565 sang Big-Endian cho bộ truyền SPI LCD */
    lv_draw_sw_rgb565_swap(px_map, pixels);
    
    gpio_set_level(TFT_DC,1);
    spi_transaction_t t={.length=pixels*16,.tx_buffer=px_map};
    ESP_ERROR_CHECK(spi_device_polling_transmit(spi_lcd,&t));
    lv_display_flush_ready(disp_drv);
}

void gateway_display_register_lvgl(void) {
    disp = lv_display_create(LCD_WIDTH, LCD_HEIGHT);
    lv_display_set_buffers(disp, buf1, buf2, sizeof(buf1), LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(disp, flush_cb);
}
