# Prism Video Player

Prism Video Player is a lightweight macOS desktop application built with Python and PySide6. It enables network MIDI triggers to simultaneously play and independently position multiple video layers on screen.

## Key Features

- **Multi-Layer Video Playback**: Simultaneously trigger and play multiple videos at once.
- **Dynamic Zones**: Map videos to user-defined screen "Zones" (x, y, width, height relative to a logical 1920x1080 canvas). Updates to a zone's geometry dynamically adjust all active video layers using that zone in real-time.
- **Visual Zone Previewer & Live Canvas**: High-fidelity dark themed preview showing your screen zones, which acts as a live playback screen rendering playing videos when the secondary projection screen is turned off. Videos transition between screens seamlessly in real-time.
- **Layering Hierarchy (Z-Index)**: Custom overlay controls to determine which video displays on top (e.g., small overlays over a full-screen background).
- **Playlist Editor & Zoom Fit**: Map individual videos to specific MIDI channels/notes, zones, and aspect ratio crop modes (Letterbox, Stretch, Crop/Zoom) to make mismatched files fit their boxes perfectly.
- **Network MIDI Integration**: Connect to physical MIDI hardware, RTP MIDI network sessions, or spin up a local **Virtual MIDI Port** directly from the application for seamless integration with software like Ableton Live, Logic, or QLab.
- **Config Persistence**: Automatically saves and loads your zones, playlists, MIDI settings, and window placements to `config.json`.

---

## Installation & Setup

1. **Prerequisites**: Ensure you have Python 3.9+ installed on your macOS machine.
2. **Setup Environment**:
   Inside this directory, set up the Python virtual environment and install the required dependencies:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

---

## Running the Application

Launch the application using the Python interpreter in your virtual environment:

```bash
venv/bin/python3 prism_player.py
```

### Display Control
By default, the application opens two windows:
1. **Control Panel**: The main editor layout for managing zones, playlists, and MIDI connections.
2. **Projection Screen**: The borderless canvas window displaying the video layers.
   - **Move & Scale**: Drag this window onto your secondary screen (e.g., projector or LED wall).
   - **Double-Click**: Toggle Fullscreen mode.
   - **Escape Key**: Exit Fullscreen.
   - **Canvas Preview Fallback**: If you close this screen, videos will automatically reparent and play inside the **Canvas Preview** box on the Control Panel. Re-opening the screen moves playing videos back to the projection screen.

---

## MIDI Configuration Guide

### 1. Sequential Mapping (Defaults)
When you add files to the playlist, MIDI triggers are mapped sequentially:
- First Video: Note 1, Channel 1
- Second Video: Note 2, Channel 1
- ...
- 128th Video: Note 1, Channel 2 (automatically shifting note count to channel 2)

### 2. Using a Local Virtual Port
If you want to trigger videos from an app running on the same Mac (like Ableton, QLab, or Logic Pro):
1. In the bottom **Network MIDI Setup** panel, check **Create Virtual Port**.
2. Click **Connect**.
3. A virtual MIDI port named `Prism Virtual Input` will be created on your system.
4. Open your DAW or MIDI sender and choose `Prism Virtual Input` as a MIDI destination.
5. Send Note On events on the mapped channel and note numbers to trigger your video files.

### 3. Using macOS IAC Driver (Built-in MIDI loopback)
1. Open **Audio MIDI Setup** utility on your Mac (`Applications/Utilities`).
2. Show the MIDI Studio (`Window` > `Show MIDI Studio`).
3. Double-click **IAC Driver** and check **Device is online**.
4. In Prism, click **Refresh** in the MIDI Setup panel, select the `IAC Driver` port, and click **Connect**.

### 4. Global MIDI Panic Trigger
- Sending a **MIDI Note 127 on Channel 16** serves as a global Panic trigger.
- When received, Prism will immediately stop all active video playbacks, matching the behavior of clicking the red **PANIC (Stop All)** button on the UI.

---

## Playlist Editor Column Details

- **Video File**: Click the thumbnail preview button to browse/load video files (supports `.mp4`, `.mov`, `.avi`, `.mkv`).
- **Play From (s)**: Start time offset in seconds.
- **Play To (s)**: Stop time offset in seconds (set to `0.0` or `End` to play through to the end).
- **Zone**: Choose which zone this video renders in.
- **Zoom Mode**: Set the aspect ratio fit mode:
  - `Letterbox`: Fills the box showing black bars (maintains original ratio).
  - `Stretch`: Stretches the video to fill the zone dimensions exactly.
  - `Crop/Zoom`: Expands the video to cover the entire zone, cropping off overlapping edges.
- **MIDI Note**: Custom Note selector (displays note names e.g., `C# -1 (1)`).
- **MIDI Ch**: Select a specific MIDI channel (1-16) or set to `All` to respond to any channel.
- **Actions**:
  - `▶` Play Now (Manual trigger)
  - `■` Stop (Stop manual or MIDI triggered playback for this row)
  - `🗑` Delete row (automatically adjusts stacking order of remaining items)

---

## MIDI Troubleshooting & Feedback Prevention

If you experience double-triggering or a **MIDI feedback loop** (e.g., cues executing recursively or sluggish interface behavior), it is because MIDI messages are being echoed externally. 

**Prism is strictly input-only (it does not open MIDI output ports and never transmits MIDI messages).** Any loopback is occurring within your external software configuration.

### How to Fix Loops:
1. **Disable "MIDI Thru" / "MIDI Echo"**:
   - In QLab, Ableton Live, or Logic Pro, check your MIDI settings. Turn off "MIDI Echo" or "MIDI Thru" for the port connected to Prism.
2. **Avoid "All MIDI Inputs" (Omni)**:
   - If QLab is listening to "All Inputs," it may pick up messages that it sends itself to the loopback bus. Configure QLab tracks or triggers to listen strictly to specific MIDI hardware input ports, rather than the IAC Driver or Virtual Port.
3. **Use Dedicated Channels**:
   - Set QLab to output triggers strictly on a specific channel (e.g., Channel 1), and configure other devices on different channels.
4. **Clean up IAC Driver Connections**:
   - Open macOS **Audio MIDI Setup** > **MIDI Studio** > double-click **IAC Driver**.
   - Check if you have manual patch connections drawn. If you route the output of Bus 1 straight back into its input in the MIDI Studio UI, macOS will hard-loop all traffic. Remove any custom routing lines.

---

## Packaging as a macOS Application (.app)

You can package Prism Video Player into a standard, double-clickable macOS application bundle (`.app`) that runs without opening a terminal window.

### Step 1: Install PyInstaller
With your virtual environment active, install `pyinstaller`:
```bash
venv/bin/pip install pyinstaller
```

### Step 2: Build the App Bundle
Run PyInstaller with the `--windowed` (or `-w`) flag:
```bash
venv/bin/pyinstaller --windowed --noconsole --name "Prism Video Player" --clean prism_player.py
```

### Step 3: Launch the Application
- Once compilation is complete, you will find a new `dist/` directory inside your project folder.
- Inside `dist/`, you will see **`Prism Video Player.app`**.
- You can drag this `.app` file directly into your macOS `/Applications` folder.
- Double-click to open it just like any native Mac application!


