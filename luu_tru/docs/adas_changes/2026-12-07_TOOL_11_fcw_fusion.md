# FCW radar fallback

Keep 320 FP32 and GUI. Poll radar even when YOLO has no detection or stale frame; radar-only near target produces WARNING, combined vision/near radar DANGER. No inference that both sensors refer to same object. UNKNOWN when evidence unavailable. Threshold 45 cm retained as experimental model-track setting. Test modes remain local, no actuator commands. UI displays vision and fused source separately. Existing CYD HTTP 404 still unresolved; no fallback to shared alert APIs. No firmware or LDW changes. Four tests added, hardware validation pending.
