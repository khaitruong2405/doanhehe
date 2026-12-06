# LKA_LIGHT_V4 — Python-only, base V3
Install into D:\chat_lol after stopping all ADAS Tools/Core and disconnecting motor power.
Run `py -3.11 .\LKA_LIGHT_V4\install.py D:\chat_lol`.
Expected: INSTALL PASS: LKA_LIGHT_V4. Then start Tool 03.
The installer checks source fingerprints, compiles before writing, backs up to saoluu,
and rolls back on write/verification failures. Optional changes (Scanline and UI IPC
rate caps) are only applied if the source fingerprint matches; OPTIONAL SKIP is not
a forced overwrite. The two V3 Core files must match.

Changes:
- Disable the supplementary voice observation HTTP job (camera/turn prediction voice).
  Firmware may announce camera lost if it previously received observations, because
  its voice monitor expires observations after 2.5 seconds; logic board power cycle
  with motor power disconnected resets historical observation state. No AEB/FCW
  or LDW feature toggles are changed.
- Prioritize fresh CYD status and Assist; LDW still gets a slot when timing allows.
  One persistent connection, no retries of uncertain motor-related commands.
  LDW notifications on CYD may be intermittent if HTTP cannot meet its short TTL;
  Tool 03 continues computing/displaying LDW. Do not treat this as a road-ready system.
- Publish same-frame Scanline and Murtaza metadata before UI image encoding;
  render on separate latest-only queues, target cap 8 FPS. Preserve original frame
  timestamps and epoch, reject stale frames, do not increase 300/800 ms limits.
- Vectorize the original Scanline lane-pair scoring, preserve scoring equations,
  candidate order, refinement, tracking, and thresholds. Only apply if audit source matches.
- Optional IPC polling caps; no camera firmware, CYD, F103, Murtaza gain, ROI, moving
  average, watchdog, AEB or PWM mixer changes. YOLO remains user-selectable; turn it
  off for this LKA-only test. Close other tools and camera viewers.
- This is a model-vehicle patch; no motor is started by installer/tests.

Local tests (not CYD/Windows or real road):
- Syntax of all five source files: PASS.
- Installer on a reconstructed V3 source tree: PASS; subsequent --check: already installed.
- 22 synthetic images, including multi-line, clutter, blank and random noise:
  Scanline status, observation dict and rendered pixels matched the audit baseline.
  Median old 85.3 ms, new 36.8 ms; maxima 119.4 / 50.9 ms on test environment.
- Actual Core.send_guidance with mocked HTTP: Curve +20, valid frame => Trim +7;
  400 ms old frame => invalid, zero trim; expired settings => disarm, disable request.
- Actual perception on synthetic frame without renderer: metadata published,
  43.0 ms compute, 43.8 ms age. Camera and YOLO imports stubbed locally.
- Renderer preserved timestamps and rejected previous epoch.
- Actual scheduler step, simulated clock, fixed job durations from V3 mean
  (status 128 ms, assist 130 ms, LDW 124 ms): 60 seconds, 113 status calls,
  226 assist calls, 113 LDW calls, zero observation, armed stayed true;
  max gaps (start-to-start) 532 ms status, 268 ms assist, 532 ms LDW.
  This test does not model Wi-Fi spikes/timeouts or prove real vehicle operation.
- No motor, firmware build/flash or CYD traffic was performed.

Before testing motion: motor power disconnected; STOP; toggle LKA OFF then ON;
check ARMED, valid and timing for 60 seconds, then controlled wheels-raised test,
verify ACK active/PWM delta while pressing TIEN and zero on release.
If disarmed, blocked, stale, or timeout, stop; no automatic rearm.
