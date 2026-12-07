# Restore original LDW interface

Original UI backup: backup/tool1-original-ui-20261207. Prior acceptance snapshot: backup/tool1-before-ui-restore-20261207.

Restore existing five-group toolbar, camera display, ROI, BEV, mask and lane diagnostics. Direct camera receiver replaces shared core subscription; no background service from this entry point. Remove selectable LKA PWM and YOLO from live LDW UI; retain old modules for other tools. Suppress outgoing LDW while offline-video or screen-test windows are open. Existing LiveLDW BEV analyzer and its own freshness/confirmation/HTTP worker retained. Add BEV calibration menu and LDW state label. Fix direct launcher import path and Wi-Fi Python version. No firmware changes. GUI, test modes, resource isolation and measurement require hardware validation; CI does not exercise interactive Tk windows.
