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
- `test_lane_d_dashboard_android.py`: two tests that expected the old mock app now check the real app (permission list, speed caps, network hosts). All 1,078 Python tests pass.

## 4.1

- Fixed (safety): obstacle distances were measured from the robot's start point, not from the
  robot. They now use `rt/utlidar/robot_pose`; without it autopilot will not move the real robot.
  This was in 4.0 and in the 3.x code. Don't use autopilot on a real robot with those.
- New: Free roam (plans routes to the least-known spots, routes around places that boxed it in,
  looks around, stretches, waves, rests) with a saved map, separate for simulator and robot.
- Fixed: the simulator recorded phantom walls at 4 m.
- New test: `android/tests/ExplorerTest.java` (40 virtual rooms).
- Not tested on a robot: the pose message format and frame match are assumed. No drop or stair
  detection; obstacles lower than about 10 cm are ignored. No person detection on the real robot.

## 4.2
- New: Autopilot > Follow. Locks on a person-sized LiDAR blob 0.6-3.5 m ahead once it walks (still objects ignored), keeps 1.8 m, disarms if the app is backgrounded,
  stops if lost or ambiguous. No backing up, no detours, up to 0.5 m/s. Test: `android/tests/FollowTest.java`.
- Not tested on a robot or phone. Android UI files were not compiled (no Android SDK here).
  Unverified: whether the Go2 voxel map leaves trails behind moving people.

## 4.3
- New: headlight on/off + brightness (Off/Low/Med/High/Max, slider 0-10) and
  face LED colors (white/red/yellow/green/cyan/blue/purple) + flash, via the
  VUI service (`rt/api/vui/request`, api 1005 brightness, 1007 LED color).
  View tab card in the APK, same controls in the web app. Saved, re-applied
  on connect, color re-sent every 4 min (robot color is timed). Lights need
  a validated link, not ARM.
- Not tested on a robot: VUI ids/params from community WebRTC drivers.

## 4.4
- Twin Relay is now a prominent card on Home and Autopilot (was buried in
  Settings as "Remote assistant link"): tap Start Twin Relay, big 6-digit
  code to send Twin, status + Stop on the same card. Settings card renamed
  Twin Relay. Header shows "Twin Relay ON <code>".
