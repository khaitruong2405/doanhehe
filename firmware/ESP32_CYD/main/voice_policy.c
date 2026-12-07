#include "voice_policy.h"
#include <string.h>
void vp_init(voice_policy_t *p) { memset(p,0,sizeof(*p));p->enabled=p->turns=p->adas=true;p->volume=50; }
bool vp_lamp_event(int id) {return id==V_TURN_LEFT||id==V_TURN_RIGHT||id==V_HAZARD;}
bool vp_lamp_fresh(const voice_policy_t *p,uint32_t now) {return p->lamp_seen&&(uint32_t)(now-p->lamp_rx)<=300U;}
static int lamp_id(const voice_policy_t *p) {return p->lamp_mode=='H'?V_HAZARD:p->lamp_mode=='L'?V_TURN_LEFT:p->lamp_mode=='R'?V_TURN_RIGHT:-1;}
void vp_lamp(voice_policy_t *p,uint32_t now,uint32_t seq,char mode,uint8_t mask,bool rising) {
 uint8_t expected=mode=='L'?1:mode=='R'?2:mode=='H'?3:mode=='O'?0:255;
 if(expected==255||(mask&&mask!=expected)||(rising&&!mask))return;
 if(vp_lamp_fresh(p,now)) {
  uint32_t delta=seq-p->lamp_seq;
  if(!delta||delta>=0x80000000U)return;
 } else p->lamp_pending=false;
 bool changed=mode!=p->lamp_mode||mask!=p->lamp_mask;
 p->lamp_seen=true;p->lamp_rx=now;p->lamp_seq=seq;p->lamp_mode=mode;p->lamp_mask=mask;
 if(changed||!mask)p->lamp_pending=false;
 if(rising&&mask&&p->enabled&&p->volume) {p->lamp_pending=true;p->lamp_edge_rx=now;}
}
int vp_priority(int id) {
 if(id==V_HAZARD||id==V_TURN_LEFT||id==V_TURN_RIGHT)return 110;
 if(id==V_AEB)return 100;
 if(id==V_ECU_LOST)return 95;
 if(id==V_FCW)return 90;
 if(id==V_CAMERA_LOST)return 85;
 if(id==V_LDW_LEFT||id==V_LDW_RIGHT)return 80;
 if(id==V_LANE_LOST)return 70;
 if(id==V_STOPPED)return 65;
 if(id==V_LKA)return 60;
 return 20;
}
static bool ldw_event(int id) {return id==V_LDW_LEFT||id==V_LDW_RIGHT;}
static uint32_t stable(int id) {
 if(ldw_event(id))return 0; /* Tool 1 already confirms multiple fresh frames. */
 if(id==V_AEB||id==V_BOOT)return 0;
 if(id==V_ECU_LOST||id==V_CAMERA_LOST||id==V_LANE_LOST)return 1000;
 if(id==V_PREDICT_LEFT||id==V_PREDICT_RIGHT)return 600;
 return 350;
}
void vp_set(voice_policy_t *p,int id,bool active,uint32_t now,uint32_t ttl) {
 if(id<0||id>=V_COUNT)return;
 voice_slot_t *s=&p->slots[id];
 if(ldw_event(id)&&!active) {memset(s,0,sizeof(*s));return;}
 /* Re-arm only after 200ms continuously false. A one-frame dropout must
    not clear consumed and replay a sentence. TTL is never refreshed by false. */
 if(!active) {
  if(!s->active)return;
  if(!s->clearing) {s->clearing=true;s->clear_since=now;}
  if((uint32_t)(now-s->clear_since)>=200)memset(s,0,sizeof(*s));
  return;
 }
 if(s->clearing&&(uint32_t)(now-s->clear_since)>=200)memset(s,0,sizeof(*s));
 s->clearing=false;
 if(!s->active||(int32_t)(now-s->expires)>=0) { s->since=now;s->consumed=false; }
 s->active=true;s->expires=now+(ttl>30000?30000:ttl);
}
bool vp_valid(const voice_policy_t *p,int id,uint32_t now) {
 if(id<0||id>=V_COUNT||!p->enabled||p->volume==0)return false;
 if(vp_lamp_event(id))return vp_lamp_fresh(p,now)&&p->lamp_mask&&lamp_id(p)==id;
 bool signal=vp_lamp_fresh(p,now)&&lamp_id(p)>=0;
 if(signal && (ldw_event(id)||(p->lamp_mode=='H'&&(id==V_AEB||id==V_FCW))))return false;
 if(id>=V_PREDICT_LEFT&&id<=V_TURN_RIGHT&&!p->turns)return false;
 if(id>=V_FCW&&id<=V_ECU_LOST&&!p->adas)return false;
 const voice_slot_t *s=&p->slots[id];
 return s->active&&(!s->clearing||(uint32_t)(now-s->clear_since)<200)&&(int32_t)(now-s->expires)<0&&(uint32_t)(now-s->since)>=stable(id);
}
int vp_next(const voice_policy_t *p,uint32_t now) {
 int best=-1;
 bool higher=vp_valid(p,V_AEB,now)||vp_valid(p,V_FCW,now);
 int light=lamp_id(p);
 if(light>=0 && vp_valid(p,light,now) && p->lamp_pending && (uint32_t)(now-p->lamp_edge_rx)<=120U)best=light;
 for(int i=0;i<V_COUNT;i++) {
  if(vp_lamp_event(i))continue;
  const voice_slot_t *s=&p->slots[i];
  bool due=!s->consumed||(ldw_event(i)&&(uint32_t)(now-s->last_play)>=360U);
  if(due&&!s->clearing&&vp_valid(p,i,now)&&!(ldw_event(i)&&higher)&&
     (best<0||vp_priority(i)>vp_priority(best)))best=i;
 }
 return best;
}
void vp_consume(voice_policy_t *p,int id) { if(id>=0&&id<V_COUNT)p->slots[id].consumed=true; }
void vp_consume_at(voice_policy_t *p,int id,uint32_t now) {
 if(vp_lamp_event(id)){p->lamp_pending=false;return;}
 if(id>=0&&id<V_COUNT){p->slots[id].consumed=true;p->slots[id].last_play=now;}
}

/* Only actual warning categories may produce sound in the simplified build. */
bool voice_warning_event(int id) {
 return id==V_FCW||id==V_AEB||id==V_LDW_LEFT||id==V_LDW_RIGHT||
        id==V_LKA||id==V_LANE_LOST||id==V_CAMERA_LOST||id==V_ECU_LOST;
}
