#include <assert.h>
#include <stdio.h>
#include "motor_control.h"
#include "../../Core/Src/radar.c"
GPIO_TypeDef mock_gpio_a,mock_gpio_b;
TIM_TypeDef mock_tim;
RCC_TypeDef mock_rcc;
CoreDebug_Type mock_core;
DWT_Type mock_dwt;
uint32_t SystemCoreClock=72000000U,mock_tick=1000U,mock_irq;
GPIO_PinState mock_echo=GPIO_PIN_SET;
extern void TIM3_IRQHandler(void);

static void locked(void)
{
    const char *cmds[]={"MODE:MANUAL","GO","RUN","M:-50,-50","M:100,100",
        "V:-40","V:40","ADAS:OFF","AEB:OFF","MODE:AUTO","AEBTEST:START:50",
        "AEBTEST:KEEP","STOP","MODE:MANUAL","RUN"};
    for (unsigned i=0;i<sizeof(cmds)/sizeof(cmds[0]);++i) {
        assert(Motor_OnLine(cmds[i])); Motor_Process();
        assert(motor_left_percent==0 && motor_right_percent==0);
    }
    Motor_SetDirect(-50,50); Motor_SetUserTargetSpeed(50);
    Motor_SetOverride(1); Motor_ResumeUser(); Motor_Process();
    assert(Motor_GetUserTargetSpeed()==0 && Motor_GetOverride()==0);
    int16_t l,r; Motor_GetUserPair(&l,&r); assert(l==0 && r==0);
    /* Deliberate injection checks last-line ISR defense. */
    motor_left_percent=-100; motor_right_percent=100; mock_tim.SR=TIM_SR_UIF;
    TIM3_IRQHandler(); assert((mock_gpio_a.BSRR & 0xffffU)==0U);
    Motor_Process(); assert(motor_left_percent==0 && motor_right_percent==0);
}
int main(void)
{
    assert(Motor_Init()==HAL_OK); Radar_Init(); locked();
    Radar_Process(); assert(iso_stage==0);
    mock_tick+=ISO_WARMUP_MS-1U; Radar_Process(); assert(iso_stage==0);
    mock_tick++;
    const unsigned masks[]={1,4,2,7};
    const unsigned order[]={2,0,2,1};
    for (unsigned stage=1;stage<=4;++stage) {
        unsigned counts[3]={0};
        uint32_t start=mock_tick;
        for (unsigned slot=0;slot*RADAR_TRIGGER_PERIOD_MS<ISO_MEASURE_MS;++slot) {
            mock_tick=start+slot*RADAR_TRIGGER_PERIOD_MS; Radar_Process();
            assert(iso_stage==stage && !iso_final);
            unsigned i=order[slot%4];
            if (masks[stage-1] & (1U<<i)) ++counts[i];
            for (unsigned j=0;j<3;++j) assert(radar_readings[j].attempts==counts[j]);
        }
        /* Mock last active echo as a long completed pulse (instead of stuck high). */
        unsigned i=stage==1?0:stage==3?1:2;
        radar_readings[i].attempts++;
        publish(i,0,47000U); ++counts[i];
        assert(iso_outside[i]==1U);
        mock_tick=start+ISO_MEASURE_MS; Radar_Process();
        assert(iso_final && iso_stage==stage);
        for (unsigned j=0;j<3;++j) {
            RadarDiagnostic d; uint32_t seq; uint8_t mask;
            assert(Radar_IsolationReport(j,&d,&seq,&mask));
            assert(seq==(ISO_TAG|ISO_FINAL|stage) && mask==masks[stage-1]);
            assert(d.attempts==counts[j] && d.age_ms==(j==i?1U:0U));
        }
        locked(); mock_tick+=ISO_HOLD_MS-1U; Radar_Process(); assert(iso_stage==stage);
        mock_tick++;
    }
    Radar_Process(); assert(iso_stage==4 && iso_final); locked();
    puts("PASS isolation cadence, counter reset, tagged final snapshots, permanent motor lock");
    return 0;
}
