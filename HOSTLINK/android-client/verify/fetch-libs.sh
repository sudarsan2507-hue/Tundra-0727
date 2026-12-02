#!/usr/bin/env bash
# Downloads the jars used by the type-check build (all from Maven Central) into ./libs.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p libs && cd libs
M=https://repo1.maven.org/maven2
get() { [ -f "$2" ] || curl -sSfL -o "$2" "$1"; }
get $M/org/robolectric/android-all/15-robolectric-14663667-2/android-all-15-robolectric-14663667-2.jar android-all.jar
get $M/io/getstream/stream-webrtc-android/1.3.10/stream-webrtc-android-1.3.10.aar webrtc.aar
get $M/com/journeyapps/zxing-android-embedded/4.3.0/zxing-android-embedded-4.3.0.aar zxing-embedded.aar
unzip -oqj webrtc.aar classes.jar && mv classes.jar webrtc.jar
unzip -oqj zxing-embedded.aar classes.jar && mv classes.jar zxing-embedded.jar
echo "libs ready"
