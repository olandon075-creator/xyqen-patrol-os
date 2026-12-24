#!/usr/bin/env bash
# Patrol OS Android companion (MOCK stub) — direct toolchain, no Gradle.
# JDK + Android SDK symlinked from ~/workspace/xyqen-travel-android/tools.
set -euo pipefail
cd "$(dirname "$0")"

export JAVA_HOME="$PWD/tools/jdk"
export PATH="$JAVA_HOME/bin:$PATH"
SDK="$PWD/tools/android-sdk"
BT="$SDK/build-tools/34.0.0"
ANDROID_JAR="$SDK/platforms/android-34/android.jar"
APP=app/src/main
OUT=build
rm -rf "$OUT/classes" "$OUT/dex" "$OUT/gen"
mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex"

echo "== compile resources =="
"$BT/aapt2" compile --dir "$APP/res" -o "$OUT/res.zip"

echo "== link (APK) =="
"$BT/aapt2" link -o "$OUT/unsigned.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$APP/AndroidManifest.xml" \
  --java "$OUT/gen" \
  "$OUT/res.zip"

echo "== javac =="
find "$APP/java" "$OUT/gen" -name '*.java' > "$OUT/sources.txt"
javac -encoding UTF-8 -source 11 -target 11 -classpath "$ANDROID_JAR" \
  -d "$OUT/classes" @"$OUT/sources.txt" 2> >(grep -v 'bootstrap class path' >&2)

echo "== d8 =="
"$BT/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$OUT/dex" \
  $(find "$OUT/classes" -name '*.class')

echo "== keystore =="
KS="$PWD/patrol-release.keystore"
PASS_FILE="$PWD/keystore-password.txt"
if [ ! -f "$KS" ]; then
  python3 -c "import secrets,string; print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(32)))" > "$PASS_FILE"
  chmod 600 "$PASS_FILE"
  keytool -genkeypair -keystore "$KS" -alias patrol -keyalg RSA -keysize 2048 \
    -validity 10000 -storepass "$(cat "$PASS_FILE")" -keypass "$(cat "$PASS_FILE")" \
    -dname "CN=Patrol OS, O=XYQEN, C=US" >/dev/null 2>&1
  echo "generated release keystore (password in keystore-password.txt, 0600)"
fi

echo "== package + sign APK =="
cp "$OUT/unsigned.apk" "$OUT/packaged.apk"
(cd "$OUT/dex" && zip -q ../packaged.apk classes.dex)
mkdir -p "$OUT/assets" && cp -r "$APP/assets" "$OUT/" && (cd "$OUT" && zip -0 -qr packaged.apk assets)
"$BT/zipalign" -f 4 "$OUT/packaged.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign --ks "$KS" --ks-pass "pass:$(cat "$PASS_FILE")" \
  --key-pass "pass:$(cat "$PASS_FILE")" \
  --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true \
  --out "$OUT/patrol.apk" "$OUT/aligned.apk"

echo "== verify APK =="
"$BT/apksigner" verify --verbose "$OUT/patrol.apk" | sed -n "1,5p"
"$BT/aapt2" dump badging "$OUT/patrol.apk" | sed -n "1,8p"
echo "-- permissions audit --"
"$BT/aapt2" dump permissions "$OUT/patrol.apk" || true
ls -la "$OUT/patrol.apk"
sha256sum "$OUT/patrol.apk"
mkdir -p "$HOME/workspace/your_files"
cp "$OUT/patrol.apk" "$HOME/workspace/your_files/xyqen-patrol.apk"
cp "$OUT/patrol.apk" "$HOME/workspace/your_files/xyqen-go.apk"
echo "APK -> ~/workspace/your_files/xyqen-patrol.apk (v4.4 code44 Twin Relay card on Home+Autopilot, new 5-tab UI, dual joysticks, photo/PLY export, autopilot map, LiDAR camera, night vision, ARM/DISARM, pkg com.xyqen.go, fw1.1.15/data2=3, real-dog untested)"
