# LKA acceptance follow-up

- Steering error = curve + 0.5 * lateral offset, in image pixels, existing sign convention. Gain/deadband/limit/slew remain. Sign must be verified on raised wheels; not metric lateral control.
- Width slider 0 now auto-learns from >=3 consistent FULL frames (15-sample median). Manual width overrides. Single-side tracking uses recent observed trace and never learns from inferred boundaries. Maximum 3 s from last FULL, 500 ms continuity, trim cap 5 unchanged. No blind restart.
- HOLD rejection reasons differentiated; explicit STOP clears previous fault, successful command clears stale warning. Existing session, brake and watchdog checks unchanged; no automatic retry or re-arm. No claim that physical HOLD root cause is fixed.
- Network cycle subtracts request processing time from nominal interval (25 ms floor); GET and POST RTT shown. Same GET snapshot displays CYD command alongside STM32 PWM and command age; not exact command-to-actuation correlation because STM32 does not echo command ID. No increased timeout.
- Tool 1/2, STM32 and AEB unchanged. CYD build/flash required. Unit tests and lifted-wheel acceptance required before dynamic testing.
