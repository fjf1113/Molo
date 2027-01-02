# iPhone app · iPhone 端

SwiftUI, iOS 17+. The Xcode project is generated from `project.yml` by [XcodeGen](https://github.com/yonaskolb/XcodeGen); personal build settings live in `Config.xcconfig` (git-ignored).

```sh
./configure.sh               # Team ID, bundle ID, optional server address → Config.xcconfig; generates and opens the project
./configure.sh --no-health   # same, without HealthKit (for free Apple ID / SideStore / Codemagic unsigned IPA)
```

Pair with the Mac server by scanning the QR code from `.venv/bin/python server/molo_server.py pair` (the app registers the `molo://` URL scheme).

**Language:** follows the iPhone (English / 简体中文, with in-app override). **Demo:** toggle in Settings → About & Demo, long-press the Today title for 1.2 s, or launch with `-demo`.

## Tabs

- **Device** — 3D modular pendant (lanyard / magnetic / clip + explode view), battery, upload queue status, one-tap mark, Device Center sync status.
- **Today** — narrative timeline with filters (`只看重点` / `压力波动` / `我的标记` / `全部`), X-Ray coverage & audio output/charging overlay, and scene mark editing. *(Note: audio playback & speaker voiceprint claiming are available in the Mac `/admin` web console; the legacy `TimelineView` / `ReplayView` chain is not currently wired into the main `TodayView` tab.)*
- **Summary** — `每日` (Work / Life / Todos with offline Apple Reminders / Marks + in-app Codex/Gemini follow-up chat), `周期` (Weekly / Monthly / Yearly / Custom reports), `经验` (Playbook approval inbox, categories & AI distill), `画像` (**「AI 眼里的你」** monthly self-mirror portrait & 30-day snapshot).
- **Settings** — offline-first status header + 4 progress bars (pendant / watch / location / reminders), Display & Appearance switches, Reminders schedule, Notifications, Health Sync (iCloud JSON / Shortcuts), Data Sources (location, motion, read-only Calendar context, audio output & charging), Voice & Speaker Personas, Home Mac links, cellular upload, retention, and Demo mode.

## Key Files

| File | Role |
|---|---|
| `MoloApp.swift`, `RecordView.swift` | App root, tab shell & shared day/timeline container |
| `Pendant.swift`, `Hardware.swift`, `Firmware.swift` | BLE scan, encrypted bond, audio stream, battery, hardware settings & diagnostics |
| `ChunkStore.swift`, `DeviceHealth.swift` | 10 s Opus chunk queue with SHA-256 ACK verification & deadman monitor |
| `Net.swift`, `MoloAPI.swift` | Multi-endpoint link (LAN / mDNS / Tailscale), pairing, Keychain token & offline review cache |
| `Context.swift`, `MoloShortcuts.swift`, `HealthSyncView.swift` | Location, motion, read-only Calendar context, audio/charging telemetry, Shortcuts & iCloud Health sync |
| `HomeView.swift`, `MoloTitleStyle.swift`, `PulseStackCard.swift`, `pendant.html`, `pendant3d.js`, `pendant-model.js` | Device tab, customizable top-left title font/size/effect (incl. bundled OFL fonts) & WebGL 3D pendant assets |
| `TodayView.swift`, `TimelineView.swift`, `MoloMarksAndCenter.swift` | Today narrative timeline, X-Ray overlay, shared calendar/style helpers & scene marks |
| `SummaryV5.swift`, `MoloReviewsView.swift`, `PhoneReminders.swift` | Summary tab shell, daily/periodic/playbook views & offline Apple Reminders receipt sync |
| `MoloChatView.swift` | In-app single-review dual-model (Codex / Gemini) follow-up chat |
| `MoloMirrorView.swift` | 「AI 眼里的你」 monthly portrait & 30-day trial snapshot viewer |
| `SettingsView.swift`, `ThemeV5.swift` | Settings tab, theme tokens & shared API models |
| `Demo.swift`, `DemoV5.swift`, `demo-day.json` | Fictional demo mode engine & dataset (zero real personal data) |

Background: the app stays active via Bluetooth background mode while the pendant is connected; audio is buffered on-device until acknowledged by the Mac server.
