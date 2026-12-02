#pragma once
#include <stdint.h>
#include <stddef.h>
#include "driver/rmt_encoder.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/** RMT clock: 10 MHz (80 MHz APB / 8). 3.5 MHz is not an integer divisor of 80 MHz. */
#define TAP_RMT_RES_HZ   10000000u
#define Z80_CLK_HZ       3500000u

/** One TAP block (flag..checksum), passed as primary_data to rmt_transmit(). */
typedef struct {
    const uint8_t *data;
    size_t len;
} tap_block_t;

typedef struct {
    uint32_t turbo_percent;   /* 100 = ROM timing */
    uint32_t pause_ms;        /* silence after each block */
} tap_encoder_config_t;

esp_err_t tap_encoder_new(const tap_encoder_config_t *cfg, rmt_encoder_handle_t *ret);

/** T-states -> RMT ticks with rounding and turbo scaling. */
uint32_t tap_tstates_to_ticks(uint32_t tstates, uint32_t turbo_percent);

#ifdef __cplusplus
}
#endif
