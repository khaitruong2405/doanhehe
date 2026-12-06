#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
/* Cloud is secondary to local phone control; never tight-loop allocation errors. */
static inline uint32_t cloud_retry_ms(unsigned failures) {
    if(!failures)return 200;
    if(failures>=6)return 30000;
    return 1000U<<(failures-1);
}
static inline bool cloud_memory_low(size_t free_bytes,size_t largest) {
    return free_bytes<32768U||largest<16384U;
}
