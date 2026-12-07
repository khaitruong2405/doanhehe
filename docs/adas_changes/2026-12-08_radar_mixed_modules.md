# Mixed ultrasonic modules: normal F103 firmware, 2026-12-08

Parent: 9ebaa697f6236d9c18d074a2af7ed32e41d169d9. Installed hardware confirmed by user: LEFT/RIGHT RCWL-9610A design, 3.3 V, PB4/PB5 and PB10/PB11; CENTER classic crystal HC-SR04, 5 V, PB6/PB7. All echo signals direct; shared ground through step-down supply with L298N. Do not change wiring/power or move LEFT to 5 V with direct PB5 echo. Ground topology is not evidence of clean voltage rails.

References: https://cdn.sparkfun.com/assets/6/7/a/d/1/Ultrasonic_Ranging_Module_HC-SR04-R__SEN-28798.pdf ; https://make.net.za/wp-content/datasheets/HC-SR04%202022%20Version%20Datasheet%20-%20Original.pdf . Both use pulse-width GPIO interface; 20 us trigger and 70 ms acoustic slot retained. No verified 47 ms no-target signature for either installed unit. No switch to I2C/UART sensor mode, no invented per-model timeout. Existing 3-completed-out-of-range confirmation remains an experimental model-vehicle policy, not proof of an unobstructed path.

Driver changes: reject late rising/falling edges at ISR even when foreground loop has not serviced timeout; 30 ms rise, 60 ms high, total deadline 5 ms before next nominal trigger slot (65 ms at 70 ms); recheck ECHO low before arming; record actual trigger start tick; preserve status 2/3 and telemetry layout. Keep 300/400 ms liveness, 3 confirmations, TTC, PWM/watchdog, GPIO and isolation lock. Pending held distance from previous commit now decreases by ceil(age_ms/10) cm, floored at 2 cm, before existing distance brake. 1 m/s is an engineering reserve for this model, not a measured maximum relative speed; accepted-age extension remains 580/960 ms. Does not classify unknown pulses as a fresh measured clearance. Physical sensing, moving-target risk, supply ripple and UART integrity remain unresolved. Not validated for road vehicles.

Updated existing host regression expectations for the prior pending policy and actual late edge path; no new diagnostic tool. No local hardware flash, no claim of passing CI until verified.

Build: py -3.11 firmware/ADAS/tests/aeb_host_20261207/build_stm32.py --ttc 1 --isolation 0 --output firmware/ADAS/Debug/ADAS_normal_mixed.elf
