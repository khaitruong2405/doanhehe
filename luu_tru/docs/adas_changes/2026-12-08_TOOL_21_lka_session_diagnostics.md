# TOOL_21 — LKA session diagnostics (2026-12-08)

User requested session diagnosis only; further UI and offline modes deferred.
- Replace generic LKA session unavailable with all failed gate reason codes.
- Preserve every previous session requirement; validate generation uint32 consistently with POST.
- FEATURE_STATE_UNCONFIRMED means CYD feature synchronization is not confirmed; it is not a claim that AEB is braking or disabled.
- CYD gateway_web.c resets LKA permission on feature resynchronization; actual cause requires live read-only status from the laptop.
- No firmware changes, no motion commands added, no Tool 1/2 behavior changes.
- Added mocked session tests for each gate and malformed status. Physical acceptance and actual root cause pending.
