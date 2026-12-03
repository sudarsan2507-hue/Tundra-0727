# Android permissions and platform limits

## Manifest permissions
| Permission | Why | Granted how |
|---|---|---|
| `INTERNET`, `ACCESS_NETWORK_STATE` | WSS/HTTPS to the host, reconnect on network change, network diagnostics | automatic |
| `FOREGROUND_SERVICE` | keep the host connection alive with a visible notification | automatic |
| `FOREGROUND_SERVICE_SPECIAL_USE` | foreground-service type for the persistent connection (Android 14+). `dataSync` was avoided because Android 15 limits it to 6 h/day and forbids starting it at boot | automatic (Play would require a justification; not relevant for sideloading) |
| `FOREGROUND_SERVICE_MEDIA_PROJECTION` | required to capture the screen (Android 14+) | automatic, but capture still needs the MediaProjection dialog |
| `POST_NOTIFICATIONS` | session requests, active-session indicator, transfers (Android 13+) | runtime prompt on first launch |
| `RECEIVE_BOOT_COMPLETED` | reconnect after a restart | automatic |
| `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` | lets the owner allow reliable background reconnection | owner confirms a system dialog (button in the app) |
| `REQUEST_INSTALL_PACKAGES` | hand APKs sent by the host to Android's installer | owner enables "Install unknown apps" for HOSTLINK; every install is confirmed on screen |
| `CAMERA` | scanning the pairing QR code | runtime prompt when scanning |
| `WAKE_LOCK` | used by WorkManager internals | automatic |

`<queries>` (MAIN/LAUNCHER) lets the app list launchable apps on Android 11+ without `QUERY_ALL_PACKAGES`.

## Special access the owner must enable manually
1. **Accessibility service** – Settings → Accessibility → *HOSTLINK remote control* → On. Needed only for remote
   control (taps, swipes, navigation, text) and for opening apps directly. Android shows a full-screen warning; that is expected.
   On Android 13+ sideloaded apps may first need *App info → ⋮ → Allow restricted settings*.
2. **Screen capture** – Android's "Start recording or casting?" dialog appears when a session with screen sharing is
   accepted. On Android 14+ the consent is single-use: each new stream needs a new tap (the app posts a notification).
   On Android 14 QPR2+ the owner may choose "share one app" instead of the entire screen.
3. **Unrestricted battery** – button in the app; strongly recommended for an always-reachable phone. OEM battery managers
   (Xiaomi, Huawei, Samsung "sleeping apps", …) may need HOSTLINK whitelisted as well (see dontkillmyapp.com).
4. **Install unknown apps** – only if you want to push APKs.

## What Android does not allow (and what HOSTLINK does instead)
| Wanted | Restriction | HOSTLINK behaviour |
|---|---|---|
| Unattended screen viewing | MediaProjection always needs on-device consent | Owner accepts on the phone; consent prompt delivered by notification |
| Hidden remote access | Not allowed and not wanted | Persistent notifications + Android's capture indicator; nothing is hidden |
| Starting apps from the background (Android 10+) | Background activity launch limits | Started through the accessibility service when enabled (documented exemption); otherwise a tap-to-open notification |
| Home button / system UI on some OEM skins | `performGlobalAction` support varies | Back/Home/Recents/Notifications/Quick settings are sent; failures are reported to the dashboard |
| Typing into any field | Text is injected with `ACTION_SET_TEXT`; some custom-drawn fields, games and secure fields ignore it | Error "field does not accept text input" shown on the dashboard; Enter needs Android 11+ |
| Interacting with secure windows (lock screen PIN, banking apps with FLAG_SECURE) | Captured as black / gestures may be blocked | Documented; no workaround attempted |
| Silent app install | Requires device-owner/system privileges | Android installer confirmation shown to the owner |
| Listing all installed apps | `QUERY_ALL_PACKAGES` is restricted | Lists apps with a launcher entry |
| Restart after the user force-stops the app | Android blocks all components until the user opens the app again | Owner must open the app once |
| Background service restart on Android 12+ | FGS start from background is restricted | Allowed when battery optimisation is disabled; else a "tap to reconnect" notification |
| Android 6.0 (API 23) | `dispatchGesture` needs API 24 | App installs; tap/swipe/scroll are refused with a clear error, Back/Home/text still work (`minSdk = 23`) |
