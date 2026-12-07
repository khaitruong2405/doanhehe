#include <assert.h>
#include <stdio.h>
#include "motor_control.h"
#include "../../Core/Src/radar.c"
#ifndef AEB_TTC_ACTUATION
#define AEB_TTC_ACTUATION 0
#endif
GPIO_TypeDef mock_gpio_a,mock_gpio_b;
TIM_TypeDef mock_tim;
RCC_TypeDef mock_rcc;
CoreDebug_Type mock_core;
DWT_Type mock_dwt;
uint32_t SystemCoreClock=72000000U,mock_tick=1000U,mock_irq;
GPIO_PinState mock_echo=GPIO_PIN_RESET;

static void cmd(const char *s){assert(Motor_OnLine(s));}
static void pair(int l,int r){assert(motor_left_percent==l && motor_right_percent==r);}
static void all(unsigned d){for(unsigned i=0;i<3;i++)publish(i,0,d*58U);}
static void reset_test(void){cmd("STOP");cmd("MODE:MANUAL");cmd("ADAS:ON");cmd("AEB:ON");Radar_Init();}
static void start(unsigned pwm){
    char s[40];
    cmd("MODE:AUTO");
    snprintf(s,sizeof(s),"AEBTEST:START:%u",pwm);
    cmd(s);Motor_Process();
}
int main(void){
    assert(Motor_Init()==HAL_OK);
    Radar_Init();
    mock_echo=GPIO_PIN_SET; /* no busy wait; exercise real scheduler fault path */
    const unsigned expected[]={2,0,2,1,2,0,2,1};
    for(unsigned i=0;i<8;i++){Radar_Process();assert(active==expected[i]);mock_tick+=RADAR_TRIGGER_PERIOD_MS;}
    mock_echo=GPIO_PIN_RESET;
    puts("PASS scheduler C-L-C-R");

    reset_test();all(60);start(40);pair(-40,-40);
    cmd("M:-50,-10");Motor_SetDirect(-50,-10);Motor_ResumeUser();Motor_Process();pair(-40,-40);
    mock_tick+=100U;all(12);Motor_Process();pair(0,0);assert(motor_aeb_test_state==2U);
    mock_tick+=100U;all(60);cmd("AEBTEST:KEEP");cmd("AEBTEST:START:50");Motor_Process();pair(0,0);
    assert(motor_aeb_test_state==2U);cmd("MODE:MANUAL");assert(motor_aeb_test_state==2U);
    puts("PASS AUTO authority, distance floor, latch and terminal result");

    reset_test();all(60);start(35);pair(-35,-35);
    mock_tick+=501U;all(60);Motor_Process();pair(0,0);assert(motor_aeb_test_state==5U);
    cmd("AEBTEST:KEEP");Motor_Process();pair(0,0);
    puts("PASS KEEP watchdog and no re-arm");

    reset_test();all(60);start(25);pair(-25,-25);
    publish(1,2,0);Motor_Process();pair(0,0);assert(motor_aeb_test_state==3U);
    assert(radar_fault_seq!=0U && radar_fault_mask==2U);
    assert(radar_fault_diag[1].status==2U && radar_fault_diag[1].effective_cm==RADAR_INVALID);
    reset_test();all(60);start(25);pair(-25,-25);
    cmd("AEB:OFF");pair(0,0);assert(motor_aeb_test_state==3U);
    puts("PASS echo fault and AEB OFF");

    reset_test();all(60);start(20);pair(-20,-20);
    for(unsigned i=0;i<600;i++){
        mock_tick+=100U;all(60);cmd("AEBTEST:KEEP");Motor_Process();
        pair(-20,-20);assert(motor_aeb_test_state==1U);
    }
    /* A late KEEP must not revive an expired lease even before processing. */
    mock_tick+=501U;all(60);cmd("AEBTEST:KEEP");Motor_Process();
    pair(0,0);assert(motor_aeb_test_state==5U);
    cmd("AEBTEST:KEEP");Motor_Process();pair(0,0);
    puts("PASS 60 s continuous AUTO, expired lease and no re-arm");

    reset_test();all(12);cmd("M:-40,-40");Motor_Process();pair(0,0);
    Radar_Init();all(60);cmd("M:-40,-40");Motor_Process();pair(0,0);
    cmd("STOP");cmd("M:-40,-40");Motor_Process();pair(-40,-40);
    cmd("ADAS:ON");pair(-40,-40); /* repeated enable is idempotent */
    cmd("STOP");pair(0,0);
    puts("PASS manual latch and explicit release");

    reset_test();all(60);start(20);pair(-20,-20);
    mock_tick+=301U;publish(0,0,60U*58U);publish(1,0,60U*58U);
    assert(Radar_Distance(2)==RADAR_INVALID);Motor_Process();pair(0,0);assert(motor_aeb_test_state==3U);
    puts("PASS stale center fail-safe");

    /* Existing regression updated for the bounded pending transition.
       A completed long echo does not refresh the accepted measurement. */
    reset_test();all(100);start(25);pair(-25,-25);
    uint32_t accepted=radar_readings[0].last_update_ms;
    mock_tick+=240U;publish(0,0,47240U);publish(1,0,5800U);publish(2,0,5800U);
    assert(range_state[0]==RANGE_PENDING && Radar_Distance(0)==76U);
    assert(radar_readings[0].last_update_ms==accepted);
    mock_tick+=161U;cmd("AEBTEST:KEEP");Motor_Process();pair(-25,-25);
    assert(motor_aeb_test_state==1U && Radar_Distance(0)==59U);
    mock_tick+=79U;publish(0,0,47240U);publish(1,0,5800U);publish(2,0,5800U);
    assert(Radar_Distance(0)==52U);
    mock_tick+=240U;publish(0,0,47240U);publish(1,0,5800U);publish(2,0,5800U);
    assert(Radar_Distance(0)==RADAR_NO_TARGET);
    cmd("STOP");Motor_Process();pair(0,0);
    publish(0,0,5800U);assert(Radar_Distance(0)==100U);
    publish(0,2,0);assert(Radar_Distance(0)==RADAR_INVALID);
    publish(0,0,47240U);mock_tick+=401U;publish(0,0,47240U);
    assert(outside_count[0]==1U && Radar_Distance(0)==RADAR_INVALID);
    puts("PASS out-of-range confirmation, conservative pending range and stale gap");

    reset_test();all(35);start(20);pair(-20,-20);
    mock_tick+=240U;publish(0,0,47240U);publish(1,0,5800U);publish(2,0,5800U);
    assert(Radar_Distance(0)==11U);
    Motor_Process();pair(0,0);assert(motor_aeb_test_state==2U);

    /* Check actual edge handler without creating another tool or fixture. */
    reset_test();active=0U;phase=PHASE_WAIT_RISE;start_cycles=1000U;
    mock_echo=GPIO_PIN_SET;
    mock_dwt.CYCCNT=start_cycles+RADAR_RISE_TIMEOUT_US*cycles_per_us;
    Radar_OnEdge(GPIO_PIN_5);assert(phase==PHASE_LATE_RISE);
    phase=PHASE_WAIT_RISE;mock_dwt.CYCCNT=start_cycles+200U*cycles_per_us;
    Radar_OnEdge(GPIO_PIN_5);assert(phase==PHASE_HIGH);
    mock_echo=GPIO_PIN_RESET;
    mock_dwt.CYCCNT=rise_cycles+47240U*cycles_per_us;
    Radar_OnEdge(GPIO_PIN_5);assert(phase==PHASE_COMPLETE);
    phase=PHASE_HIGH;
    mock_dwt.CYCCNT=start_cycles+RADAR_TRANSACTION_US*cycles_per_us;
    Radar_OnEdge(GPIO_PIN_5);assert(phase==PHASE_LATE_FALL);
    phase=PHASE_IDLE;
    puts("PASS pending near stop and late edge rejection");

    reset_test();publish(2,0,25U*58U);mock_tick+=140U;publish(2,0,20U*58U);
    assert(radar_ttc_shadow[2].closing_mm_s==357);
    assert(radar_ttc_shadow[2].ttc_relative_ms==560U);
    assert(Radar_TtcStationaryMs(2,50)==552U);
    assert(Radar_TtcStationaryMs(2,51)==UINT32_MAX);
    publish(2,2,0);assert(radar_ttc_shadow[2].ttc_relative_ms==UINT32_MAX);
    puts("PASS TTC arithmetic, range and invalidation");

    reset_test();all(100);start(25);pair(-25,-25);
    mock_tick+=240U;publish(0,0,30U*58U);publish(1,0,100U*58U);publish(2,0,100U*58U);
    Radar_TtcShadowUpdate(25);
    assert(radar_ttc_shadow[0].distance_cm==30U);
    assert(radar_ttc_shadow[0].ttc_relative_ms==UINT32_MAX);
    assert(Radar_TtcStationaryMs(0,25)==UINT32_MAX);
    assert(Radar_TtcStationaryMs(1,25)==UINT32_MAX);
    Motor_Process();assert(motor_aeb_test_state==1U);
    publish(1,0,12U*58U);Motor_Process();pair(0,0);
    assert(motor_aeb_test_state==2U && motor_aeb_test_detail==1U);
    puts("PASS side TTC disabled, side distance emergency stop preserved");

    reset_test();all(60);start(50);pair(-50,-50);
    mock_tick+=140U;all(20);Motor_Process();
#if AEB_TTC_ACTUATION
    pair(0,0);assert(motor_aeb_test_state==2U);
    assert(motor_aeb_test_detail==2U || motor_aeb_test_detail==3U);
    puts("PASS hybrid candidate additive TTC stop");
#else
    pair(-45,-45);assert(motor_aeb_test_state==1U);
    puts("PASS default shadow mode preserves distance slowdown");
#endif
    cmd("STOP");pair(0,0);
    reset_test();all(20);start(50);
#if AEB_TTC_ACTUATION
    pair(0,0);assert(motor_aeb_test_state==2U && motor_aeb_test_detail==3U);
    assert(motor_aeb_test_pwm==50U);
#else
    pair(-45,-45);
#endif
    puts("PASS stationary TTC profile and target telemetry");
    cmd("STOP");pair(0,0);
    puts("ALL HOST TESTS PASSED");
    return 0;
}
