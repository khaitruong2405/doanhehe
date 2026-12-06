#pragma once
#include <stdbool.h>
/* Metadata only: never authorizes PWM or clears the safety interlock. */
typedef enum { GW_AUTO_FAULT_WATCHDOG, GW_AUTO_FAULT_AEB } gateway_auto_fault_t;
void gateway_note_user_mode(bool auto_requested);
void gateway_note_auto_fault(gateway_auto_fault_t fault);
