#include "voice_policy.h"
#include <string.h>
void vp_init(voice_policy_t *p) { memset(p,0,sizeof(*p));p->enabled=p->turns=p->adas=true;p->volume=50; }
int vp_priority(int id) {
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
static uint32_t stable(int id) {
 if(id==V_AEB||id==V_BOOT)return 0;
 if(id==V_ECU_LOST||id==V_CAMERA_LOST||id==V_LANE_LOST)return 1000;
 if(id==V_PREDICT_LEFT||id==V_PREDICT_RIGHT)return 600;
 return 350;
}
void vp_set(voice_policy_t *p,int id,bool active,uint32_t now,uint32_t ttl) {
 if(id<0||id>=V_COUNT)return;
 voice_slot_t *s=&p->slots[id];
 if(!active) { memset(s,0,sizeof(*s));return; }
 if(!s->active||(int32_t)(now-s->expires)>=0) { s->since=now;s->consumed=false; }
 s->active=true;s->expires=now+(ttl>30000?30000:ttl);
}
bool vp_valid(const voice_policy_t *p,int id,uint32_t now) {
 if(id<0||id>=V_COUNT||!p->enabled||p->volume==0)return false;
 if(id>=V_PREDICT_LEFT&&id<=V_TURN_RIGHT&&!p->turns)return false;
 if(id>=V_FCW&&id<=V_ECU_LOST&&!p->adas)return false;
 const voice_slot_t *s=&p->slots[id];
 return s->active&&(int32_t)(now-s->expires)<0&&(uint32_t)(now-s->since)>=stable(id);
}
int vp_next(const voice_policy_t *p,uint32_t now) {
 int best=-1;
 for(int i=0;i<V_COUNT;i++)if(!p->slots[i].consumed&&vp_valid(p,i,now)&&
 (best<0||vp_priority(i)>vp_priority(best)))best=i;
 return best;
}
void vp_consume(voice_policy_t *p,int id) { if(id>=0&&id<V_COUNT)p->slots[id].consumed=true; }
