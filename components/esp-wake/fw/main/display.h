#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool signal_ok;
    long last_urgent_s, last_wol_s, uptime_s;
    uint32_t wol_today;
    int pc_awake;   // 1 awake, 0 asleep, -1 unknown
    int rssi;
} disp_state_t;

void display_start(void);
void display_get_state(disp_state_t *s);   // implemented in main.c
