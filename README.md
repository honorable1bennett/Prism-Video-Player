# Prism Video Player

Prism Video Player is a lightweight macOS desktop application built with Python and PySide6 for live shows. It receives MIDI triggers (hardware, network RTP-MIDI, IAC Driver, or a built-in Virtual MIDI Port) to simultaneously play and independently position multiple video layers on screen.

## Key Features

- **Multi-Layer Video Playback**: Simultaneously trigger and play multiple videos at once.
- **Dynamic Zones**: Map videos to user-defined screen "Zones" (`x`, `y`, `w`, `h` relative to a logical `1920x1080` canvas). Updates to a zone's geometry dynamically adjust all active video layers using that zone in real-time.
- **Visual Zone Previewer & Live Canvas**: Dark-themed preview showing your screen zones, which doubles as a live playback screen when the secondary projection window is hidden. Videos transition between the preview and projection screen seamlessly.
- **Collapsible Folder Tree Playlist**: Organize large sets into expandable/collapsible folder groups (`+ Add Group`, double-click to rename), drag-and-drop to reorder items or move them between groups, and drag video files directly from Finder into any folder.
- **Automatic Layering Hierarchy (Z-Index)**: Stacking order follows the top-to-bottom visual order of the playlist tree—items lower in the playlist automatically render on top of items above them, updating live as you drag-reorder.
- **Real-Time Playback Progress Sweep**: Playing video rows highlight green in the file column and sweep left-to-right as remaining playback time depletes.
- **Live-Show Safe Error Handling**: Missing or moved video files log a red warning in the Activity Log Console instead of popping up a blocking dialog, so MIDI triggers continue uninterrupted.
- **Global MIDI Panic**: Instantly stop all active video layers via the red **PANIC (Stop All)** button or by sending **MIDI Channel 16, Note 127**.
- **Strictly Input-Only MIDI**: Connects to physical MIDI hardware, RTP-MIDI network sessions, macOS IAC Driver, or a built-in **Virtual MIDI Port** (`Prism Virtual Input`) without echoing MIDI back out.
- **Config Persistence**: Automatically saves and loads your zones, hierarchical playlist, and settings to `~/.prism_config.json` (with automatic upgrade for legacy flat configs).

---

## Download (Pre-Built macOS App — Apple Silicon)

1. Download the latest `Prism-Video-Player-vX.X.X-macOS-arm64.zip` from the [GitHub Releases](https://github.com/honorable1bennett/Prism-Video-Player/releases) page.
2. Unzip it and drag **`Prism Video Player.app`** into your `/Applications` folder.
3. **First Launch (macOS Gatekeeper)**: Because the app is not notarized with an Apple Developer ID, macOS may block it on first launch. To allow it, either:
   - Run `xattr -cr "/Applications/Prism Video Player.app"` in Terminal, **or**
   - Open **System Settings → Privacy & Security** and click **Open Anyway** after attempting to launch it.

> **Intel Macs**: Pre-built releases target Apple Silicon (`arm64`). Intel Mac users can run from source or build locally using the steps below.

---

## Running from Source

1. **Prerequisites**: Python 3.9+ on macOS.
2. **Setup Environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
3. **Launch the Application**:
   ```bash
   venv/bin/python3 prism_player.py
   ```

### Display Control
By default, the application provides two views:
1. **Control Panel**: The main editor for managing zones, the playlist tree, MIDI connections, and the activity log.
2. **Projection Screen**: The borderless canvas window displaying the video layers.
   - **Move & Scale**: Drag this window onto your secondary screen (e.g., projector or LED wall).
   - **Double-Click**: Toggle Fullscreen mode.
   - **Escape Key**: Exit Fullscreen.
   - **Canvas Preview Fallback**: When the projection screen is hidden, videos automatically render inside the **Canvas Preview** box on the Control Panel.

---

## MIDI Configuration Guide

### 1. Sequential Mapping (Defaults)
When you add files to the playlist, MIDI triggers are mapped sequentially:
- First Video: Note 1, Channel 1
- Second Video: Note 2, Channel 1
- ...
- 128th Video: Note 1, Channel 2 (automatically rolling over to Channel 2)

### 2. Using a Local Virtual Port
To trigger videos from an app on the same Mac (e.g., Ableton Live, QLab, or Logic Pro):
1. In the **Network MIDI Setup** panel, check **Create Virtual Port**.
2. Click **Connect**.
3. A virtual MIDI port named `Prism Virtual Input` will appear on your system.
4. Choose `Prism Virtual Input` as a MIDI destination in your DAW/show controller and send Note On messages.

### 3. Using macOS IAC Driver (Built-in MIDI Loopback)
1. Open **Audio MIDI Setup** (`/Applications/Utilities`).
2. Open **Window → Show MIDI Studio**.
3. Double-click **IAC Driver** and check **Device is online**.
4. In Prism, click **Refresh**, select the `IAC Driver` port, and click **Connect**.

### 4. Global MIDI Panic Trigger
- Sending **MIDI Note 127 on Channel 16** triggers a global Panic, immediately stopping all active video playbacks (same as clicking the red **PANIC (Stop All)** button).

---

## Playlist Tree Columns

- **Video File / Group**: Folder name (double-click to rename) or video thumbnail button + filename. Highlights green and sweeps left-to-right during playback.
- **Play From (s)**: Start time offset in seconds.
- **Play To (s)**: Stop time offset in seconds (set to `0.0` to play through to the end).
- **Zone**: Target screen zone for the video.
- **Zoom Mode**: Aspect ratio fit mode:
  - `Letterbox`: Preserves aspect ratio with black bars if needed.
  - `Stretch`: Stretches video to fill the zone dimensions exactly.
  - `Crop/Zoom`: Fills the zone while preserving aspect ratio by cropping overflow.
- **MIDI Note**: Trigger note (`0–127`, shown with note names e.g. `C# -1 (1)`).
- **MIDI Ch**: Specific MIDI channel (`1–16`) or `All`.
- **Actions**:
  - `▶` Play Now (manual trigger)
  - `■` Stop playback for this item
  - `🗑` Delete item or group

---

## MIDI Troubleshooting & Feedback Prevention

**Prism is strictly input-only (it does not open MIDI output ports and never transmits MIDI messages).** If you experience double-triggering or a MIDI feedback loop, check your external routing:
1. **Disable "MIDI Thru" / "MIDI Echo"** in QLab, Ableton Live, or Logic Pro for the port connected to Prism.
2. **Avoid "All MIDI Inputs" (Omni)** on tracks that also output to the IAC Driver or `Prism Virtual Input`.
3. **Use dedicated MIDI channels** for Prism triggers.
4. **Check IAC Driver patch lines** in Audio MIDI Setup → MIDI Studio to make sure a bus output isn't wired back into its own input.

---

## Packaging as a macOS Application (.app)

1. Install PyInstaller in your virtual environment:
   ```bash
   venv/bin/pip install pyinstaller
   ```
2. (Optional) Regenerate the custom 8-color rainbow `icon.icns`:
   ```bash
   venv/bin/python3 generate_icon.py
   ```
3. Build the standalone `.app` bundle using the included spec file:
   ```bash
   venv/bin/pyinstaller -y --clean "Prism Video Player.spec"
   ```
4. The standalone app will be created at `dist/Prism Video Player.app`.

---

## License

MIT License — see [LICENSE](LICENSE) for details.
