#!/usr/bin/env bash
# Builds a debug-signed APK with Ubuntu packages only (no Android Studio):
#   apt-get install aapt dalvik-exchange zipalign apksigner openjdk-11-jdk-headless
# Needs an android-34 android.jar:  ANDROID_JAR=/path/to/android.jar ./build-ubuntu.sh
# The dexer (dx) cannot handle Java lambdas, so the sources avoid them.
# Optional: PACKAGE=com.example.name installs beside an existing copy.
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_JAR:?set ANDROID_JAR}"
KEYSTORE="${KEYSTORE:-build/debug.keystore}"
KEYPASS="${KEYPASS:-android}"
APP=app/src/main
OUT=build/ubuntu
rm -rf "$OUT"; mkdir -p "$OUT/gen" "$OUT/classes"
aapt package -f -m -J "$OUT/gen" -M $APP/AndroidManifest.xml -S $APP/res -I "$ANDROID_JAR" \
  ${PACKAGE:+--rename-manifest-package "$PACKAGE"} -A $APP/assets -0 wav -0 bin -F "$OUT/unsigned.apk"
javac -nowarn -encoding UTF-8 -source 8 -target 8 -classpath "$ANDROID_JAR" -d "$OUT/classes" \
  $(find $APP/java "$OUT/gen" -name '*.java')
dalvik-exchange --dex --min-sdk-version=26 --output="$OUT/classes.dex" "$OUT/classes"
(cd "$OUT" && zip -q unsigned.apk classes.dex)
zipalign -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
[ -f "$KEYSTORE" ] || keytool -genkeypair -keystore "$KEYSTORE" -alias xyqen -keyalg RSA -keysize 2048 \
  -validity 10000 -storepass "$KEYPASS" -keypass "$KEYPASS" -dname CN=XYQEN >/dev/null 2>&1
apksigner sign --ks "$KEYSTORE" --ks-pass "pass:$KEYPASS" --key-pass "pass:$KEYPASS" \
  --out build/xyqen-go.apk "$OUT/aligned.apk"
apksigner verify build/xyqen-go.apk
ls -l build/xyqen-go.apk
