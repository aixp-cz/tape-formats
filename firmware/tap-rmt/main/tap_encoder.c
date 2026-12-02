/*
 * Custom RMT encoder: turns one TAP block into pilot + sync + data bits + pause.
 *
 * The signal is treated as a stream of "half-pulses" (level, duration). Two
 * consecutive halves are packed in one rmt_symbol_word_t. Each half is <= 32767
 * ticks (15-bit field); the long pause is split into several same-level halves.
 * Symbols are produced in small chunks and handed to a copy encoder, so RAM use is
 * constant regardless of block size (pilot = ~8000 halves is generated on the fly).
 */
#include <stdlib.h>
#include <string.h>
#include "esp_check.h"
#include "esp_attr.h"
#include "tap_encoder.h"

#define PILOT_T        2168u
#define SYNC1_T        667u
#define SYNC2_T        735u
#define BIT0_T         855u
#define BIT1_T         1710u
#define PILOT_HDR_N    8063u
#define PILOT_DATA_N   3223u
#define MAX_DUR        32767u
#define CHUNK_SYMS     32

typedef enum { ST_IDLE, ST_RUN } run_state_t;

typedef struct {
    rmt_encoder_t base;
    rmt_encoder_t *copy;
    uint32_t turbo, pause_ms;
    uint32_t t_pilot, t_s1, t_s2, t_b0, t_b1;   /* ticks */
    /* per-block state */
    run_state_t st;
    const uint8_t *data;
    size_t len;
    uint32_t n_pilot;
    uint32_t n_pause_halves;
    uint32_t pause_ticks;
    uint64_t idx;          /* next half index */
    uint64_t total;        /* total halves (even) */
    rmt_symbol_word_t chunk[CHUNK_SYMS];
    size_t chunk_len;      /* symbols in chunk, 0 = empty */
} tap_encoder_t;

uint32_t tap_tstates_to_ticks(uint32_t tstates, uint32_t turbo)
{
    /* ticks = round(T * 100/turbo * RES/3.5M) */
    uint64_t num = (uint64_t)tstates * 100u * TAP_RMT_RES_HZ;
    uint64_t den = (uint64_t)turbo * Z80_CLK_HZ;
    return (uint32_t)((num + den / 2) / den);
}

static void block_begin(tap_encoder_t *e, const tap_block_t *b)
{
    e->data = b->data;
    e->len = b->len;
    e->n_pilot = (b->len && b->data[0] < 128) ? PILOT_HDR_N : PILOT_DATA_N;
    uint64_t pt = (uint64_t)e->pause_ms * (TAP_RMT_RES_HZ / 1000u);
    e->pause_ticks = (uint32_t)pt;
    uint32_t k = (uint32_t)((pt + MAX_DUR - 1) / MAX_DUR);
    uint64_t data_halves = (uint64_t)e->n_pilot + 2 + 16ull * b->len;
    if (pt && ((data_halves + k) & 1)) k++;          /* keep total even */
    if (!pt) {                                        /* no pause: pad one 1-tick low half */
        k = (data_halves & 1) ? 1 : 0;
        e->pause_ticks = k;
    }
    e->n_pause_halves = k;
    e->total = data_halves + k;
    e->idx = 0;
    e->chunk_len = 0;
    e->st = ST_RUN;
}

static inline void half_at(const tap_encoder_t *e, uint64_t i, uint32_t *level, uint32_t *dur)
{
    uint64_t data_start = (uint64_t)e->n_pilot + 2;
    uint64_t data_end = data_start + 16ull * e->len;
    if (i < e->n_pilot) {
        *level = !(i & 1); *dur = e->t_pilot;
    } else if (i == e->n_pilot) {
        *level = !(i & 1); *dur = e->t_s1;
    } else if (i == e->n_pilot + 1) {
        *level = !(i & 1); *dur = e->t_s2;
    } else if (i < data_end) {
        uint64_t j = i - data_start;
        uint8_t byte = e->data[j >> 4];
        int bit = (byte >> (7 - ((j & 15) >> 1))) & 1;
        *level = !(i & 1);                 /* idx even -> high */
        *dur = bit ? e->t_b1 : e->t_b0;
    } else {
        /* pause: line low, ticks split evenly over n_pause_halves */
        uint64_t p = i - data_end;
        uint32_t k = e->n_pause_halves, base = e->pause_ticks / k, rem = e->pause_ticks % k;
        *level = 0;
        *dur = base + (p < rem ? 1 : 0);
        if (*dur == 0) *dur = 1;
    }
}

static size_t IRAM_ATTR tap_encode(rmt_encoder_t *encoder, rmt_channel_handle_t ch,
                                   const void *primary, size_t size, rmt_encode_state_t *ret_state)
{
    tap_encoder_t *e = __containerof(encoder, tap_encoder_t, base);
    rmt_encode_state_t state = RMT_ENCODING_RESET;
    size_t encoded = 0;

    if (e->st == ST_IDLE) {
        block_begin(e, (const tap_block_t *)primary);
    }
    while (1) {
        if (e->chunk_len == 0) {
            if (e->idx >= e->total) {
                e->st = ST_IDLE;
                state |= RMT_ENCODING_COMPLETE;
                break;
            }
            size_t n = 0;
            while (n < CHUNK_SYMS && e->idx < e->total) {
                uint32_t l0, d0, l1, d1;
                half_at(e, e->idx, &l0, &d0);
                half_at(e, e->idx + 1, &l1, &d1);
                e->chunk[n].level0 = l0; e->chunk[n].duration0 = d0;
                e->chunk[n].level1 = l1; e->chunk[n].duration1 = d1;
                n++;
                e->idx += 2;
            }
            e->chunk_len = n;
        }
        rmt_encode_state_t s = RMT_ENCODING_RESET;
        encoded += e->copy->encode(e->copy, ch, e->chunk, e->chunk_len * sizeof(rmt_symbol_word_t), &s);
        if (s & RMT_ENCODING_COMPLETE) {
            e->chunk_len = 0;
        }
        if (s & RMT_ENCODING_MEM_FULL) {
            state |= RMT_ENCODING_MEM_FULL;
            break;
        }
    }
    *ret_state = state;
    return encoded;
}

static esp_err_t tap_reset(rmt_encoder_t *encoder)
{
    tap_encoder_t *e = __containerof(encoder, tap_encoder_t, base);
    e->st = ST_IDLE;
    e->chunk_len = 0;
    return rmt_encoder_reset(e->copy);
}

static esp_err_t tap_del(rmt_encoder_t *encoder)
{
    tap_encoder_t *e = __containerof(encoder, tap_encoder_t, base);
    rmt_del_encoder(e->copy);
    free(e);
    return ESP_OK;
}

esp_err_t tap_encoder_new(const tap_encoder_config_t *cfg, rmt_encoder_handle_t *ret)
{
    ESP_RETURN_ON_FALSE(cfg && ret && cfg->turbo_percent, ESP_ERR_INVALID_ARG, "tap", "arg");
    tap_encoder_t *e = calloc(1, sizeof(*e));
    ESP_RETURN_ON_FALSE(e, ESP_ERR_NO_MEM, "tap", "nomem");
    e->turbo = cfg->turbo_percent;
    e->pause_ms = cfg->pause_ms;
    e->t_pilot = tap_tstates_to_ticks(PILOT_T, e->turbo);
    e->t_s1 = tap_tstates_to_ticks(SYNC1_T, e->turbo);
    e->t_s2 = tap_tstates_to_ticks(SYNC2_T, e->turbo);
    e->t_b0 = tap_tstates_to_ticks(BIT0_T, e->turbo);
    e->t_b1 = tap_tstates_to_ticks(BIT1_T, e->turbo);
    if (!e->t_s1 || !e->t_s2 || !e->t_b0 || e->t_pilot > MAX_DUR || e->t_b1 > MAX_DUR) {
        free(e);
        return ESP_ERR_INVALID_ARG;   /* turbo percent out of RMT range */
    }
    e->base.encode = tap_encode;
    e->base.reset = tap_reset;
    e->base.del = tap_del;
    rmt_copy_encoder_config_t cc = {};
    esp_err_t err = rmt_new_copy_encoder(&cc, &e->copy);
    if (err != ESP_OK) { free(e); return err; }
    e->st = ST_IDLE;
    *ret = &e->base;
    return ESP_OK;
}
