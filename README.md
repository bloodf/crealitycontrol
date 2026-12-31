# Creality Control

English · [Português brasileiro](README.pt-BR.md)

Follow a print in OrcaSlicer using Creality LAN or a local Moonraker server. Check the job, temperatures and, on compatible Creality firmware, the optional CFS.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/crealitycontrol-hero-dark-en.png">
  <img src="assets/readme/crealitycontrol-hero-light-en.png" alt="Creality K1 Max and the Creality Control dashboard with sample data" width="100%">
</picture>

[Gallery](assets/orca-cloud) · [Editable Blender scene](assets/source/k1max.blend)

Automated tests cover monitoring, command confirmations and Spooler integration. [Share your experience](https://github.com/bloodf/crealitycontrol/issues) with your printer model and firmware version. Omit addresses, credentials and personal files. Check the printer in person before enabling controls.

[Install Creality Control on Orca Cloud](https://cloud.orcaslicer.com/p/5074c5e93708). In OrcaSlicer 2.5.4 or later, open **Plugins**, refresh the list and enable **Creality Control**.

## Build and test

Use Python 3.12, Node.js 24, npm and Google Chrome. Start at the repository root. Set `CHROME_PATH` if Chrome is in a nonstandard location.

```sh
cd ui
npm ci --ignore-scripts
npm run build
cd ..
python3 scripts/build.py
SPOOLER_SRC=/path/to/spooler-v0.48.5 python3 -m unittest discover -s tests -v
npm --prefix ui run test:page
```

`SPOOLER_SRC` names a checkout or `git archive` of [Spooler v0.48.5](https://github.com/bloodf/spooler/tree/v0.48.5) for the joint test. The test fails without it. CI checks out that exact commit in a separate folder.

In the OrcaSlicer plugin manager, choose **Install local plugin** and select `dist/crealitycontrol_any.whl`. Enable the plugin. Open **Creality Control**. The checksum is in `dist/SHA256SUMS`. The wheel includes the offline Vue page and third-party licenses. The plugin uses the Python standard library and the OrcaSlicer API at runtime.

Automated tests exercise the printer protocols and OrcaSlicer bridge with simulated responses. See the [setup checklist](docs/release.md).

## Connect

1. On the first run, use **Add printer**. To save another printer, open **Settings**.
2. Enter the printer’s private IPv4 address. **Use a unique printer name across all OrcaSlicer windows and plugins.** Duplicate names can show the wrong spool.
3. Choose **Creality LAN** for stock firmware that exposes the local WebSocket, or **Moonraker** for a printer that already runs a compatible local Moonraker instance. The default ports are 9999 and 7125 respectively. Enter a Moonraker API key if the server requires one.
4. Save and allow the private host when OrcaSlicer asks. If the connection fails, check the printer and select **Refresh**.

Choose a saved printer in **Overview**. The visible dashboard refreshes every five seconds until a status request fails. The panel shows the sample age. It clears live readings and actions after 30 seconds or when hidden. A file list error does not stop status updates. **Settings** edits printers, removes the selected printer, and switches between English and Brazilian Portuguese for the current page. The initial language follows OrcaSlicer when it uses Portuguese.

## Connections and capabilities

| Connection | What the page can show |
|---|---|
| Creality LAN | Job state, filename, progress, nozzle, bed and chamber temperatures, reported error code, and CFS telemetry when the firmware provides it. With a compatible JPEG camera and a configured port, capture a snapshot on demand. Try port 8080 for K1-family firmware that serves `/?action=snapshot`. |
| Moonraker | Job state, filename, progress, nozzle and bed temperatures from Klipper. For a JPEG camera proxied on the same printer IP, set its HTTP port if it serves `/webcam/?action=snapshot`. |

K1 and K1 Max have public reports for the stock WebSocket path. Firmware variants, including K1C/K1 SE, Ender-3 V3, Hi and K2, need to expose the same plaintext WebSocket fields for this plugin to work. Some newer Creality firmware requires a different secure protocol. Moonraker requires an existing Klipper/Moonraker installation. A Creality Hi with the optional Klipper `box` extension can also report CFS slots. Only the PLA and PETG codes observed in the [published Hi sample](docs/moonraker-cfs.md) are recognized over Moonraker. The K1 Max illustration makes no CFS compatibility claim.

- Check elapsed time, layers, diagnostics and up to 30 minutes of temperature readings where available. **Read details** requests identity and firmware information.
- **Estimated finish** shows local time while printing when the printer reports time left. The date appears if the job finishes on a different day.
- Select **Load history** to search up to 50 recent jobs by filename. [History](docs/history.md) stays in memory and cannot restart a job.
- Choose **Load files** to search up to 200 stored G-code files. On Moonraker, **File details** can show slicer, estimated time, layers and filament length.
- Use **Read project filaments** to see every CFS slot with the same material and exact RGB color. Repeat after project changes. This [read-only check](docs/project.md) leaves presets and slots untouched.
- Select **Capture snapshot** for one JPEG or **Refresh snapshots while visible** for new images after successful dashboard updates. Hiding the page or changing jobs turns it off.

### Live camera

On compatible **Creality LAN** firmware, select **Start live video** for a receive-only WebRTC session with the saved printer on port 8000. No JPEG port is required for live video. Starting video shares local connection details with the printer. The plugin does not request your camera or microphone. Use **Zoom 2×** on video or snapshots and press Escape to return. Hiding the panel, changing printers or changing jobs stops the feed.

If no frames arrive, close other camera clients and check firmware, network permissions and codec support. See [camera compatibility](docs/compatibility.md#local-video). JPEG snapshots remain a separate option where supported.

## Printer controls

**Pause, resume and cancel** start disabled for each printer. Select **Allow print controls** in **Settings** after checking the target printer. When a supported action is available, open its confirmation and check the named printer and job. The confirmation expires after 20 seconds or when you hide the page. The plugin checks the saved printer, permission and job again before sending the command. A print can still change during transmission. Check the printer before retrying any action with an uncertain result. Commands require a usable job start identity, which some firmware omits. Stock resume is withheld when recovery or an SD-card block is reported. There are no start, heater, motion, cloud account or preset editing commands.

## Device tab and Send

The plugin page works independently. Keep your current print host if you only need the dashboard.

For the optional [**Device** tab](docs/device.md#connect-a-saved-printer) in OrcaSlicer 2.5.4, use a copy of your printer preset.

1. Before enabling agents, open **Connection** on the copy. In **Physical Printer**, set **Hostname, IP or URL** to the saved printer’s private IPv4 address and port (`IP:port`). Use the saved port, usually `9999` for Creality LAN or `7125` for Moonraker. Save the copy. Skip this step if the printer is already bound to this agent.
2. Enable **Preferences > Developer > Experimental Features > Use printer agents instead of print hosts** only if you want to change how all non-Bambu printers receive jobs.
3. Edit the copy in Advanced mode. In **Basic information**, find the **Advanced** section and set **Printer Agent** to **Creality Control LAN**. Save the copy.
4. Select your printer in **Device**. OrcaSlicer may show the address as the name. Check the IP and port against the plugin page. To undo the test, restore the original preset and global preference.

Choose **Check sync setup** to compare the active preset's agent, IP and port with this printer. This diagnostic does not change any settings or run a sync. A missing or conflicting material shows a warning. Review suggested Generic profiles before applying them. The external spool is shown separately from the CFS.

The agent reports slots from a connected CFS unit on native LAN or a supported Creality Hi Moonraker setup for [manual filament sync](docs/device.md#filament-sync). When you use **Synchronize filament list from AMS**, verify each position, color and profile in OrcaSlicer before slicing. An empty or unknown slot can receive a default profile from the slicer.

For **Moonraker only**, enable **Allow G-code transfer** under **Settings** for the intended printer. Restart OrcaSlicer and authorize access to its temporary sliced files. Explicit **Send** stores the selected plate under a new name in `gcodes`. It does not start or queue a print. Transfer is independent of pause, resume and cancel. After a timeout or cancellation, inspect the file list before sending again. Native Creality LAN transfer and **Print** remain unavailable. See [setup and workflow comparison](docs/device.md) and [firmware evidence](docs/compatibility.md).

## Spooler spools in CFS positions

With [Spooler](https://github.com/bloodf/spooler) running in the same OrcaSlicer, the CFS panel shows the Spoolman spool number, name and remaining grams for each physical position. Set the spool’s **Location** in Spoolman to the printer name and position, such as `Workshop K2 S1`. Unit 1 uses S1 to S4, unit 2 S5 to S8, unit 3 S9 to S12 and unit 4 S13 to S16. The printer name must be unique in Spoolman and across all OrcaSlicer windows and plugins. Spooler has no CFS support of its own. The external spool is not matched.

The match is read only and is never made by color or material. Stale, ambiguous, partial or conflicting readings hide the spool, and so does a material family or color clearly different from the slot reading. With the Device tab, a matched spool can report Spooler’s own preset when Spooler’s printer label names the active preset’s model and nozzle size exactly. See [Spooler spools in CFS positions](docs/spooler.md) for setup and hardware limits.

## Local storage and verification

Addresses and optional Moonraker API keys are saved in OrcaSlicer's private plugin storage as `printers.json`. If another window changes the settings first, the panel reloads them. Review the new settings and repeat your change. On systems with POSIX permissions the file is written with mode 0600. The key is never returned to the page or sent to the camera. Plain LAN HTTP/WebSocket traffic is meant for a trusted local network. Only manually configured RFC 1918 IPv4 hosts are accepted, with no DNS lookup, public hosts, redirects, or discovery scan.

## Protocol references

- Stock WebSocket command envelopes, state and job fields, and `boxsInfo` request. [Creality Print Device Manager](https://github.com/CrealityOfficial/CrealityPrint/blob/master/resources/web/deviceMgr/assets/BIxG4SDh.js)
- K1/K1 Max telemetry and camera routes, CFS slots, and heartbeat format. [Creality LAN for Home Assistant](https://github.com/rathlinus/ha-creality-lan) and [Creality K1 API](https://github.com/hurricaneb/creality_k1_api)
- Moonraker printer query and print endpoints. [Moonraker printer API](https://moonraker.readthedocs.io/en/latest/external_api/printer/)
- Klipper print timing and active job state. [Klipper print statistics](https://github.com/Klipper3d/klipper/blob/master/klippy/extras/print_stats.py)

## 🧩 More plugins by bloodf

| | Plugin | What it does | |
|:-:|---|---|---|
| <img src="https://raw.githubusercontent.com/bloodf/orca_organizer/main/assets/orca-cloud/orca_organizer-tile.png" alt="Organizer icon" width="40"> | 🧩 [Organizer](https://github.com/bloodf/orca_organizer) | Arrange parts by their real outline and fill a plate with more copies. | [Install](https://cloud.orcaslicer.com/p/5bf381fd42d4) |
| <img src="https://raw.githubusercontent.com/bloodf/embedder/main/assets/orca-cloud/embedder-tile.png" alt="Embedder icon" width="40"> | 🧲 [Embedder](https://github.com/bloodf/embedder) | Magnet and NFC pockets, with the pause at the right layer. | [Install](https://cloud.orcaslicer.com/p/58222d4f9e52) |
| <img src="https://raw.githubusercontent.com/bloodf/orca_print_calculator/main/assets/orca-cloud/orca_print_calculator-tile.png" alt="Print Calculator icon" width="40"> | 💰 [Print Calculator](https://github.com/bloodf/orca_print_calculator) | Price every plate: filament, energy, labour, fees and margin. | [Install](https://cloud.orcaslicer.com/p/521c07cf6de2) |
| <img src="https://raw.githubusercontent.com/bloodf/spooler/main/assets/orca-cloud/spooler-tile.png" alt="Spooler icon" width="40"> | 🧵 [Spooler](https://github.com/bloodf/spooler) | Your Spoolman stock inside OrcaSlicer, with what is left on each spool. | [Install](https://cloud.orcaslicer.com/p/50c35dcbd6f3) |
| <img src="https://raw.githubusercontent.com/bloodf/kobracontrol/main/assets/orca-cloud/kobracontrol-tile.png" alt="Kobra Control icon" width="40"> | 🟣 [Kobra Control](https://github.com/bloodf/kobracontrol) | Run your Anycubic printer from OrcaSlicer, over your LAN or Anycubic Cloud. | [Install](https://cloud.orcaslicer.com/p/59c786285255) |
| <img src="https://raw.githubusercontent.com/bloodf/u1control/main/assets/orca-cloud/u1control-tile.png" alt="U1 Control icon" width="40"> | 🔵 [U1 Control](https://github.com/bloodf/u1control) | Run the Snapmaker U1 from OrcaSlicer: toolheads, camera, files. | [Install](https://cloud.orcaslicer.com/p/55b8c347d443) |
| <img src="https://raw.githubusercontent.com/bloodf/flashforgecontrol/main/assets/orca-cloud/flashforgecontrol-tile.png" alt="Flashforge Control icon" width="40"> | 🟠 [Flashforge Control](https://github.com/bloodf/flashforgecontrol) | Monitor Flashforge prints, temperatures and filament slots over LAN. | [Install](https://cloud.orcaslicer.com/p/56f58e9e5a45) |
| <img src="assets/orca-cloud/crealitycontrol-tile.png" alt="Creality Control icon" width="40"> | 🟢 **Creality Control** · you are here | Follow Creality prints and check CFS slots on supported firmware. | |

Each plugin works independently.

## License and attribution

GPL-3.0-only. [License](LICENSE) and [third-party credits](NOTICE.md).

When distributing code, preserve the required notices. Mark and date changes and provide corresponding source when required. This also applies to AI-assisted adaptations. For independent work inspired by the project, I appreciate the optional credit “Inspired by [Creality Control](https://github.com/bloodf/crealitycontrol) by bloodf”. See [AGENTS.md](AGENTS.md).
