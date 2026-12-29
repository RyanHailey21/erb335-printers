---
name: erb335-printers
description: "Control and inspect the UTA ERB 335 3D printers on Skynet Wi-Fi (4x Creality Ender-3 S1 Pro via OctoPrint + 4x Bambu Lab printers) using the erb335-printers CLI. Triggers on ERB 335, Skynet Wi-Fi, OctoPrint, Bambu Lab at UTA, steve.local, saed.local, kate.local, chris.local, or RoboMasters printing."
---

# UTA ERB 335 3D Printers (`erb335-printers`)

Programmatic Wi-Fi + OctoPrint control for the ERB 335 Senior Design Lab 3D printer fleet via the global `erb335-printers` CLI (backed by `scripts/printer_cli.py`, stdlib-only Python 3).

## Network
- **Wi-Fi:** SSID `Skynet` (password `t3rm1n4t0r`, 2.4 GHz Ch 1, `192.168.50.0/24`; has internet access).
  - *Windows quirk:* Switching from 6 GHz `UTA WiFi` to 2.4 GHz `Skynet` via bare `netsh` fails on stale BSS cache. Always use `erb335-printers wifi connect`, which triggers a native Windows `WlanScan` via `wlanapi.dll` first.

## Fleet on `Skynet` (8 Printers)

### 4× Creality Ender-3 S1 Pro (OctoPrint - HTTP `:80`)
- **Specs:** 220 × 220 × 270 mm, 0.4 mm nozzle, all-metal Sprite extruder (up to 300°C), heated bed (up to 110°C).
- **Filaments:** **PLA and PETG** supported (match slicer temps to the loaded spool - e.g., ~200°C / 60°C for PLA, ~230-245°C / 70-80°C for PETG). ABS is prohibited due to fumes.
- **Slicer Note:** OctoPrint's internal profile on these printers is left at `Generic RepRap Printer` (200×200×200 mm). Always slice using a **Creality Ender-3 S1 Pro** profile.
- **Bed adhesion on ERB 335 Enders.** Ensure `M420 S1 Z10` follows `G28` (auto-injected by `creality-slicer`) so the saved CR-Touch bed mesh stays active. For PLA on shared textured PEI sheets, prefer `initial_layer_print_height: 0.24`, `initial_layer_speed: 25`, `initial_layer_infill_speed: 35`, `textured_plate_temp_initial_layer: 65` (60 C after) and `close_fan_the_first_x_layers: 3`.
- Use `creality-slicer` with the exact Ender machine, process and loaded material. Give `slice_plate` separate models for native auto-arrange, or one packed 3MF to preserve placement. Use `wall_loops`, `shell_layers` and `settings` directly. Let the server resolve matching Orca profiles, inspect 3MF instances and check the bed. Compare `object_count` and both previews with the requested plate before preflight.
- **Use native Auto Brim by default.** Omit brim type and width in `slice_3d_model` and `slice_plate`. Keep parts separate on the plate so the slicer can decide per object. Check the first-layer preview for adhesion and clearance. Auto may add no brim. When an override is needed, `brim_width: 0` disables brims and a positive width in mm adds a fixed outer brim to every part.
- **Auth:** Username `student`, password `student` (session login `/api/login` + `X-CSRF-Token`, no API key).

IPs change with DHCP, so **always address Enders by name, never by a remembered IP**. If `.local` lookup fails, the CLI finds each printer by the MAC below. (IPs last seen 2026-12-27.)

| Name | Hostname | Last IP / MAC | Notes |
| :--- | :--- | :--- | :--- |
| **Steve** | `steve.local` | `192.168.50.107` / `d8:3a:dd:6a:3a:dc` | Active |
| **Saed** | `saed.local` | `192.168.50.108` / `d8:3a:dd:6a:3a:ed` | Active |
| **Kate** | `kate.local` | `192.168.50.101` / `d8:3a:dd:6a:3b:17` | Active |
| **Chris** | `chris.local` | `192.168.50.105` / `d8:3a:dd:6a:39:e2` | Excluded from default `status` (pass `--all`) |

### 4× Bambu Lab Printers (LAN MQTT `:8883` + FTPS `:990`)
*(All 4 Bambu printers - `h2d`, `p1s-1`, `p1s-2`, `a1` - currently run in **Bambu Cloud mode** for team access. Read-only MQTT status and FTPS SD-card upload work via each printer's 8-digit LAN Access Code; `erb335-printers upload` automatically patches empty `printer_model_id=""` in `Metadata/slice_info.config` for CLI-sliced `.gcode.3mf` files so Bambu Studio accepts them cleanly (`N2S` for A1, `C12` for P1S, `O1D` for H2D). When slicing Bambu profiles headlessly via `bambu-studio.exe --load-settings`, always merge both `"inherits"` and `"include"` template JSONs so native start/end G-code, ABL, and Textured PEI Z-offset `G29.1 Z-0.02` are preserved, and export native `.gcode.3mf` with `--export-3mf <bare-filename>` + `--outputdir` so `Metadata/slice_info.config` and thumbnails are included.)*

#### Automated Cloud-Mode Print Start (via `windows-mcp` + Bambu Studio)
On Cloud-mode Bambu printers (Authorization Control blocks unsigned LAN MQTT `project_file` start), automate starting an uploaded `.gcode.3mf` through the signed-in Bambu Studio desktop client using `windows-mcp`:
1. Focus Bambu Studio via `windows-mcp` `PowerShell` (`Get-Process -Name 'bambu-studio'` -> `ShowWindow(..., 9)` + `SetForegroundWindow(...)`).
2. Take a `Snapshot(use_vision=True, use_ui_tree=False)` and click **Device -> Storage -> Model** (and **Refresh** if the new file is not listed yet).
3. Click **Print** on the uploaded `.gcode.3mf` card, verify the green **Send** button is enabled with the right printer, plate, filament, ABL, and flow calibration settings, then click **Send**.
4. Confirm `RUNNING` / heating state with `erb335-printers status <printer>`.

| IP | Serial (TLS Cert) | Model |
| :--- | :--- | :--- |
| `192.168.50.103` | `0948AD532300868` | H2D (`094`) |
| `192.168.50.110` | `01P00C4B2900458` | P1S (`01P00C`) |
| `192.168.50.111` | `01P00A442101323` | P1S / P1P (`01P00A`) |
| `192.168.50.112` | `03919C450503017` | A1 (`039`) |

## Lab Rules & Pre-Print Checklist
- **Always render and inspect slice previews before printing:** Never start a print on any printer (OctoPrint or Bambu Lab) without first rendering and showing/checking the G-code preview images (first layer + isometric view via `gcode_preview.py` or the slicer) to verify flat orientation, bed fit, zero overlaps, and support placement.
- Verify the physical bed is clear, filament is loaded and matches the sliced material/temps, and no Out of Order tag is posted before printing.
- Supervise initial layers in person; control OctoPrint printers via OctoPrint rather than the touchscreen.

## Ender checks

Run `erb335-printers preflight part.gcode --material PETG` locally before
dispatch. Compare the reported material, first-layer targets, walls, infill
and SHA-256 with the previewed slice. The CLI checks absolute XYZ, relative E
S1 Pro files for mesh restore, heater shutdown and move bounds including XY
arcs. Use plain, unnumbered PrusaSlicer or Orca/Bambu G-code with a full
home and relative I/J arc centers. This check does not simulate firmware or
validate arbitrary macros. Low travel counts straight-line distances over
1 mm near the first layer.
Long crossings warrant a look at retraction lift. Preflight cannot verify
physical clearance, surface condition or the actual loaded spool.

For an authorized start on a named Ender, use
`erb335-printers upload steve part.gcode --print --material PETG --sha256 DIGEST`.
This checks the bytes, requires idle and sends one upload. A JSON receipt
means OctoPrint reported Printing with the matching local path and size.
On timeout or mismatch, check live status before acting. Never resend to
recover a receipt or log. Avoid a separate select/start to bypass a failed check.

For leveling diagnosis use `erb335-printers mesh steve --log terminal.txt`
on a saved M503 transcript. For live reads on an idle Ender, the optional
websocket-client package is required. From the skill folder run
`uv run --with websocket-client python scripts/printer_cli.py mesh steve`.
Save stdout as JSON and use `--compare previous.json` to see pointwise
changes for that printer. This sends only M503. A 4×4 mesh describes the
bed shape. Verify actual nozzle clearance separately before changing the
probe offset. Keep calibration writes, heat, movement and print starts explicit.

## CLI Reference (`erb335-printers`)

```powershell
# Wi-Fi (native WlanScan + connect to Skynet)
erb335-printers wifi status
erb335-printers wifi connect
erb335-printers wifi fix-profiles          # removes duplicate lowercase 'skynet' profile

# Bambu Lab local cache & DHCP-proof discovery (~/.config/erb335-printers/bambu.json)
erb335-printers bambu sync-codes           # discovers Bambu IPs + seeds local cache from BambuStudio.conf
erb335-printers bambu discover             # re-scans subnet (:8883) and refreshes cached IPs
erb335-printers bambu set h2d --serial 0948AD532300868 --code 12345678

# Unified fleet status (OctoPrint + Bambu Lab + AMS trays)
erb335-printers status                     # steve, saed, kate + h2d, p1s-1, p1s-2, a1
erb335-printers status --all               # includes chris
erb335-printers status --octoprint         # OctoPrint only
erb335-printers status --bambu             # Bambu Lab only
erb335-printers status h2d                 # single printer

# Files & uploading (.gcode -> OctoPrint; .gcode or .gcode.3mf -> Bambu FTPS :990)
erb335-printers files steve --limit 10
erb335-printers upload steve .\part.gcode --select
erb335-printers upload steve .\part.gcode --print
erb335-printers upload a1 .\part.gcode --print   # auto-wraps to .gcode.3mf + starts via LAN MQTT (requires Developer Mode)
erb335-printers job a1 start --file part.gcode.3mf

# Temperatures, job control & live watch
erb335-printers temp steve --tool 235 --bed 75   # PETG example
erb335-printers temp steve --tool 200 --bed 60   # PLA example
erb335-printers job steve start                  # start | pause | resume | cancel
erb335-printers job a1 done                      # confirm external-spool load prompt (07FF-8007) over MQTT
erb335-printers watch h2d --interval 5           # live monitor (works for OctoPrint & Bambu)

# OctoPrint serial connection
erb335-printers connect steve
erb335-printers disconnect steve
```
