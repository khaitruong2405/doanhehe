/* Voice observes existing state only. Never changes mode, AEB or wheel commands. */
#include "voice_manager.h"
#include "gateway_state.h"
#include "gateway_http.h"
#include "ui/vars.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include <stdint.h>
static portMUX_TYPE observation_lock=portMUX_INITIALIZER_UNLOCKED;
static uint32_t camera_stamp;
extern bool gateway_voice_aeb_applied(void);
extern bool gateway_voice_lka_applied(void);
static bool camera_seen, camera_online, lane_known;
static int prediction;
void voice_camera_observation(bool online,int turn,bool lane) {
 portENTER_CRITICAL(&observation_lock);
 camera_stamp=(uint32_t)(esp_timer_get_time()/1000ULL);camera_seen=true;camera_online=online;prediction=turn;lane_known=lane;
 portEXIT_CRITICAL(&observation_lock);
}
void voice_monitor_tick(void) {
 static uint32_t last;
 static bool camera_ever=false,ecu_seen=false,mode_seen=false,previous_manual=true,mode_changed=false,motor_seen=false;
 uint32_t now=(uint32_t)(esp_timer_get_time()/1000ULL);
 if((uint32_t)(now-last)<100) { return; }
 last=now;
 gateway_snapshot_t s;gateway_state_snapshot(&s);
 bool seen,online,lane;int turn;
 portENTER_CRITICAL(&observation_lock);
 seen=camera_seen;online=camera_online&&(uint32_t)(now-camera_stamp)<2500;lane=lane_known;turn=prediction;
 portEXIT_CRITICAL(&observation_lock);
 if(s.ecu_online)ecu_seen=true;
 if(seen&&online)camera_ever=true;
 bool manual=get_var_is_mode_manual();
 if(mode_seen&&manual!=previous_manual)mode_changed=true;
 previous_manual=manual;mode_seen=true;
 voice_event_set(V_MANUAL,mode_changed&&manual,2000);
 voice_event_set(V_AUTO,mode_changed&&!manual,2000);
 voice_event_set(V_ECU_LOST,ecu_seen&&!s.ecu_online,2000);
 voice_event_set(V_CAMERA_LOST,camera_ever&&!online,2000);
 voice_event_set(V_LANE_LOST,seen&&online&&!lane,2000);
 voice_event_set(V_PREDICT_LEFT,seen&&online&&lane&&turn==-1,1800);
 voice_event_set(V_PREDICT_RIGHT,seen&&online&&lane&&turn==1,1800);
 voice_event_set(V_FCW,get_var_adas_fcw()&&gateway_state_get_fcw()!=0,1500);
 voice_event_set(V_LKA,get_var_adas_lka()&&gateway_voice_lka_applied(),500);
 /* LDW comes exclusively from authenticated, fresh Tool 1 observations. */
 voice_ldw_gate(get_var_adas_ldw());
 /* BRAKE:ON is confirmed MCU telemetry. Do not equate a preview or requested PWM with braking. */
 voice_event_set(V_AEB,s.ecu_online&&get_var_adas_aeb()&&((s.brake_valid&&s.brake_active)||gateway_voice_aeb_applied()),2000);
 if(s.ecu_online&&s.motor_valid&&s.motor_running)motor_seen=true;
 voice_event_set(V_STOPPED,motor_seen&&s.ecu_online&&s.motor_valid&&!s.motor_running,2000);
 /* Actual left/right turn and LKA intervention need confirmed feedback not
    present in today's protocol. Clips exist but are deliberately not inferred. */
}
