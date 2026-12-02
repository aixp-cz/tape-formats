/* ZX Spectrum TAP player: plays embedded demo.tap on a GPIO via RMT (10 MHz). */
#include <stdint.h>
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_err.h"
#include "driver/rmt_tx.h"
#include "sdkconfig.h"
#include "tap_encoder.h"

static const char *TAG = "tap";

extern const uint8_t tap_start[] asm("_binary_demo_tap_start");
extern const uint8_t tap_end[]   asm("_binary_demo_tap_end");

#define MAX_BLOCKS 32

void app_main(void)
{
    rmt_channel_handle_t ch = NULL;
    rmt_tx_channel_config_t txc = {
        .gpio_num = CONFIG_TAP_GPIO,
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .resolution_hz = TAP_RMT_RES_HZ,
        .mem_block_symbols = 128,
        .trans_queue_depth = 2,
    };
    ESP_ERROR_CHECK(rmt_new_tx_channel(&txc, &ch));

    rmt_encoder_handle_t enc = NULL;
    tap_encoder_config_t ec = { .turbo_percent = CONFIG_TAP_TURBO_PERCENT, .pause_ms = CONFIG_TAP_PAUSE_MS };
    ESP_ERROR_CHECK(tap_encoder_new(&ec, &enc));
    ESP_ERROR_CHECK(rmt_enable(ch));

    rmt_transmit_config_t tc = { .loop_count = 0 };
    tc.flags.eot_level = 0;

    static tap_block_t blocks[MAX_BLOCKS];
    int nb = 0;
    const uint8_t *p = tap_start;
    while (p + 2 <= tap_end && nb < MAX_BLOCKS) {
        uint16_t len = p[0] | (p[1] << 8);
        p += 2;
        if (len < 2 || p + len > tap_end) { ESP_LOGE(TAG, "bad TAP block"); break; }
        blocks[nb].data = p; blocks[nb].len = len; nb++;
        p += len;
    }
    ESP_LOGI(TAG, "%d blocks, GPIO %d, turbo %d%%", nb, CONFIG_TAP_GPIO, CONFIG_TAP_TURBO_PERCENT);

    for (int i = 0; i < nb; i++) {
        ESP_LOGI(TAG, "queue block %d: %u bytes, flag 0x%02X", i, (unsigned)blocks[i].len, blocks[i].data[0]);
        ESP_ERROR_CHECK(rmt_transmit(ch, enc, &blocks[i], sizeof(blocks[i]), &tc));
    }
    ESP_ERROR_CHECK(rmt_tx_wait_all_done(ch, -1));
    ESP_LOGI(TAG, "done");
    vTaskDelay(portMAX_DELAY);
}
