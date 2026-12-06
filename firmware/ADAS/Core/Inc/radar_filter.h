#ifndef RADAR_FILTER_H
#define RADAR_FILTER_H
#include <stdint.h>
typedef struct { uint32_t values[3]; uint8_t used, bad; } RadarFilter;
/* Non-overlapping batches: all three echoes must be valid. */
static inline uint8_t RadarFilter_Add(RadarFilter *f, uint32_t value, uint32_t *result)
{
    if (value == 999U) f->bad = 1U;
    f->values[f->used++] = value;
    if (f->used < 3U) return 0U;
    uint32_t a=f->values[0], b=f->values[1], c=f->values[2], t;
    if(a>b){t=a;a=b;b=t;} if(b>c){t=b;b=c;c=t;} if(a>b){t=a;a=b;b=t;}
    *result = f->bad ? 999U : b;
    f->used = f->bad = 0U;
    return 1U;
}
static inline uint8_t RadarRearAlarm(uint8_t active, uint32_t distance)
{
    if (distance == 999U) return 0U;
    return active ? distance < 20U : distance <= 15U;
}
#endif
