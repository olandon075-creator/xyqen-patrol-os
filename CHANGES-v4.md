# XYQEN Go 4.0

## New interface
- Five tabs: Home, Drive, View, Autopilot, More. One design system (`Ui.java`).
- STOP on every screen. Dual joysticks, speed presets, posture buttons.
- Guided setup, welcome prompt, first-run checklist.

## New features
- Photo capture, point-cloud (.ply) export, autopilot map with tap-to-add route,
  simulator with people and animals, saved preferences.

## Fixed
- Held joystick is now re-sent every 100 ms (it only sent while the finger moved).
- Battery / mode telemetry was cut off before parsing.
- Motion requests are dropped, not queued, while the data channel is closed.
- Connecting used an Android 13 API and would crash on older phones.
- Voice input and multicast discovery were missing Android requirements.

## Removed
- Non-functional face-enrolment and object-recognition buttons; decorative map,
  scenario and hero images from the screens (asset files are still in the tree).

## Not working from this source copy
- In-app Unitree key fetch: the signing string is redacted (`UnitreeKeyFetch.signSecret`).
  It switches back on when the string is restored.
- Firmware below 1.1.15 (data2=2): the shared key is redacted (`RobotLink.signal`).

## Not verified
- Not run on any phone, emulator or robot. Compiled and unit-tested only.
- `web/` and `dashboard/` were not redesigned.
- `test_lane_d_dashboard_android.py` already failed on 3.x (it expects an old stub).
