#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef enum {
 V_BOOT,V_AUTO,V_MANUAL,V_PREDICT_LEFT,V_PREDICT_RIGHT,
 V_TURN_LEFT,V_TURN_RIGHT,V_FCW,V_AEB,V_LDW_LEFT,V_LDW_RIGHT,
 V_LKA,V_LANE_LOST,V_CAMERA_LOST,V_ECU_LOST,V_STOPPED,V_HAZARD,V_COUNT
} voice_id_t;
typedef struct {bool active,consumed,clearing;uint32_t since,expires,clear_since,last_play;} voice_slot_t;
typedef struct {voice_slot_t slots[V_COUNT];bool enabled,turns,adas;uint8_t volume; bool lamp_seen,lamp_pending; char lamp_mode; uint8_t lamp_mask; uint32_t lamp_seq,lamp_rx,lamp_edge_rx;} voice_policy_t;
void vp_init(voice_policy_t *p);
void vp_set(voice_policy_t *p,int id,bool active,uint32_t now,uint32_t ttl);
int vp_priority(int id);
bool vp_valid(const voice_policy_t *p,int id,uint32_t now);
int vp_next(const voice_policy_t *p,uint32_t now);
void vp_consume(voice_policy_t *p,int id);
void vp_consume_at(voice_policy_t *p,int id,uint32_t now);

bool voice_warning_event(int id);

bool vp_lamp_fresh(const voice_policy_t *p,uint32_t now);
bool vp_lamp_event(int id);
void vp_lamp(voice_policy_t *p,uint32_t now,uint32_t seq,char mode,uint8_t mask,bool rising);
