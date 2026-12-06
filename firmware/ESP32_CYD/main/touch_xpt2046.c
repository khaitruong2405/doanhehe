#include "touch_xpt2046.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_log.h"

static const char *TAG_TOUCH = "TOUCH_XPT2046";
static spi_device_handle_t spi_touch;

static int16_t last_x = 0;
static int16_t last_y = 0;

static int32_t map_coord(int32_t val, int32_t in_min, int32_t in_max, int32_t out_min, int32_t out_max) {
    if (in_max == in_min) return out_min;
    int32_t ret = (val - in_min) * (out_max - out_min) / (in_max - in_min) + out_min;
    if (out_min < out_max) {
        if (ret < out_min) ret = out_min;
        if (ret > out_max) ret = out_max;
    } else {
        if (ret < out_max) ret = out_max;
        if (ret > out_min) ret = out_min;
    }
    return ret;
}

static uint16_t xpt2046_cmd(uint8_t cmd) {
    uint8_t tx[3] = {cmd, 0x00, 0x00};
    uint8_t rx[3] = {0, 0, 0};
    spi_transaction_t t = {
        .length = 24,
        .tx_buffer = tx,
        .rx_buffer = rx,
    };
    spi_device_polling_transmit(spi_touch, &t);
    return (((uint16_t)rx[1] << 8) | rx[2]) >> 3;
}

// Lọc nhiễu trung vị 5 mẫu ADC của màn hình điện trở XPT2046
static uint16_t xpt2046_read_filtered(uint8_t cmd) {
    uint16_t samples[5];
    for (int i = 0; i < 5; i++) {
        samples[i] = xpt2046_cmd(cmd);
    }
    // Sắp xếp nổi bọt
    for (int i = 0; i < 4; i++) {
        for (int j = i + 1; j < 5; j++) {
            if (samples[i] > samples[j]) {
                uint16_t tmp = samples[i];
                samples[i] = samples[j];
                samples[j] = tmp;
            }
        }
    }
    // Lấy trung bình 3 giá trị ở giữa (loại bỏ giá trị min và max đột biến)
    return (samples[1] + samples[2] + samples[3]) / 3;
}

void touch_xpt2046_init(void) {
    gpio_config_t irq_conf = {
        .pin_bit_mask = (1ULL << TOUCH_IRQ),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = 0,
        .pull_down_en = 0,
    };
    gpio_config(&irq_conf);

    spi_bus_config_t buscfg = {
        .miso_io_num = TOUCH_MISO,
        .mosi_io_num = TOUCH_MOSI,
        .sclk_io_num = TOUCH_CLK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 32,
    };
    spi_bus_initialize(SPI3_HOST, &buscfg, SPI_DMA_DISABLED);

    spi_device_interface_config_t devcfg = {
        .clock_speed_hz = 2000000, // 2.0 MHz
        .mode = 0,
        .spics_io_num = TOUCH_CS,
        .queue_size = 3,
    };
    spi_bus_add_device(SPI3_HOST, &devcfg, &spi_touch);

    // Kích hoạt PENIRQ của XPT2046 ở chế độ Power-Down (0x90)
    xpt2046_cmd(0x90);

    ESP_LOGI(TAG_TOUCH, "XPT2046 cam ung da khoi tao thanh cong!");
}

bool touch_xpt2046_read(int16_t *x, int16_t *y) {
    // 1. Kiểm tra chân ngắt chạm phần cứng IRQ (khi ấn vào sẽ ở mức LOW = 0)
    bool irq_pressed = (gpio_get_level(TOUCH_IRQ) == 0);
    // Đo áp lực chạm Z1 (0xB0 giữ PENIRQ luôn bật)
    uint16_t z1 = xpt2046_cmd(0xB0);

    // Khi không có ngắt IRQ và áp lực Z1 < 40 -> coi như nhả tay
    if (!irq_pressed && z1 < 40) {
        return false;
    }

    // 2. Lấy mẫu toạ độ X (0xD0) và Y (0x90) có lọc nhiễu 5 mẫu
    uint16_t raw_x = xpt2046_read_filtered(0xD0);
    uint16_t raw_y = xpt2046_read_filtered(0x90);

    // Kiểm tra tính hợp lệ của toạ độ ADC (12-bit)
    if (raw_x < 80 || raw_x > 4020 || raw_y < 80 || raw_y > 4020) {
        return false;
    }

    // 3. Chuyển đổi toạ độ cảm ứng sang toạ độ màn hình hiển thị 320x240:
    // Trục X bị lật gương (bấm số 3 ra số 1) -> đảo ngược chiều ánh xạ: 3700 -> 0, 200 -> 320
    *x = map_coord(raw_y, 3700, 200, 0, 320);
    *y = map_coord(raw_x, 3800, 240, 0, 240);

    return true;
}

void touch_indev_read_cb(lv_indev_t *drv, lv_indev_data_t *data) {
    (void)drv;
    int16_t x, y;
    if (touch_xpt2046_read(&x, &y)) {
        last_x = x;
        last_y = y;
        data->state = LV_INDEV_STATE_PR;
        data->point.x = x;
        data->point.y = y;
    } else {
        data->state = LV_INDEV_STATE_REL;
        // BẮT BUỘC: Giữ lại toạ độ điểm chạm cuối cùng khi nhả tay!
        // Nếu không có toạ độ này, LVGL sẽ xem điểm nhả tay ở (0,0) và huỷ toàn bộ sự kiện CLICK của nút bấm!
        data->point.x = last_x;
        data->point.y = last_y;
    }
}
