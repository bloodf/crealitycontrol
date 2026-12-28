# Creality Control

English · [Português brasileiro](README.pt-BR.md)

Follow a print in OrcaSlicer using Creality LAN or a local Moonraker server. Check the job, temperatures and, on compatible Creality firmware, the optional CFS.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/crealitycontrol-hero-dark-en.png">
  <img src="assets/readme/crealitycontrol-hero-light-en.png" alt="Creality K1 Max and the Creality Control dashboard with simulated data" width="100%">
</picture>

[Gallery](assets/orca-cloud) · [Editable Blender scene](assets/source/k1max.blend)

Source preview. The illustration and simulated dashboard show the intended workflow. Installation in a running OrcaSlicer and operation on a physical printer still need validation.

## Build and test

Use Python 3.12, Node.js 24, npm and Google Chrome. Start at the repository root. Set `CHROME_PATH` if Chrome is in a nonstandard location.

```sh
cd ui
npm ci --ignore-scripts
npm run build
cd ..
python3 scripts/build.py
python3 -m unittest discover -s tests -v
npm --prefix ui run test:page
```

Install `dist/crealitycontrol_any.whl` from a file in the OrcaSlicer plugin manager. Open **Creality Control**. The checksum is in `dist/SHA256SUMS`. The wheel includes the offline Vue page and third-party licenses. The plugin uses the Python standard library and the OrcaSlicer API at runtime.

Tests use simulated printers and a local stand-in for the OrcaSlicer bridge. See the [validation checklist](docs/release.md).

## Connect

1. On the first run, use **Add printer**. To save another printer, open **Settings**.
2. Enter a distinct name and the printer's private IPv4 address.
3. Choose **Creality LAN** for stock firmware that exposes the local WebSocket, or **Moonraker** for a printer that already runs a compatible local Moonraker instance. The default ports are 9999 and 7125 respectively. Enter a Moonraker API key if the server requires one.
4. Save and allow the private host when OrcaSlicer asks. If the connection fails, check the printer and select **Refresh**.

Choose a saved printer in **Overview**. The visible dashboard refreshes every five seconds until an error occurs. **Settings** edits printers, removes the selected printer, and switches between English and Brazilian Portuguese for the current page. The initial language follows OrcaSlicer when it uses Portuguese.

## Connections and capabilities

| Connection | What the page can show |
|---|---|
| Creality LAN | Job state, filename, progress, nozzle, bed and chamber temperatures, reported error code, and CFS telemetry when the firmware provides it. With a compatible JPEG camera and a configured port, capture a snapshot on demand. Try port 8080 for K1-family firmware that serves `/?action=snapshot`. |
| Moonraker | Job state, filename, progress, nozzle and bed temperatures from Klipper. For a JPEG camera proxied on the same printer IP, set its HTTP port if it serves `/webcam/?action=snapshot`. |

K1 and K1 Max have public reports for the stock WebSocket path. Firmware variants, including K1C/K1 SE, Ender-3 V3, Hi and K2, need to expose the same plaintext WebSocket fields for this plugin to work. Their compatibility is unverified. Some newer Creality firmware requires a different secure protocol. The Moonraker option requires a separately configured Klipper/Moonraker installation, and stock CFS data is available only through the supported Creality payload.

**Pause, resume and cancel** start disabled for each printer. Select **Allow print controls** in **Settings** only when ready to test that printer. When a supported action is available, open its confirmation and check the named printer and job. The confirmation expires after 20 seconds. The plugin checks the job again before sending the command. A print can still change during transmission. Check the printer before retrying any action with an uncertain result. Commands require a usable job start identity, which some firmware omits. Stock resume is withheld when recovery or an SD-card block is reported. No start, upload, heat, movement, cloud account, or preset changes are included. The plugin page is independent of OrcaSlicer's built-in Device and Print/Send paths.

## Local storage and verification

Addresses and optional Moonraker API keys are saved in OrcaSlicer's private plugin storage as `printers.json`. On systems with POSIX permissions the file is written with mode 0600. The key is never returned to the page or sent to the camera. Plain LAN HTTP/WebSocket traffic is meant for a trusted local network. Only manually configured RFC 1918 IPv4 hosts are accepted, with no DNS lookup, public hosts, redirects, or discovery scan.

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
| <img src="https://raw.githubusercontent.com/bloodf/flashforgecontrol/main/assets/orca-cloud/flashforgecontrol-tile.png" alt="Flashforge Control icon" width="40"> | 🟠 [Flashforge Control](https://github.com/bloodf/flashforgecontrol) | Monitor Flashforge prints, temperatures and filament slots over LAN. | [Source](https://github.com/bloodf/flashforgecontrol/tree/main) |
| <img src="assets/orca-cloud/crealitycontrol-tile.png" alt="Creality Control icon" width="40"> | 🟢 **Creality Control** · you are here | Follow Creality prints and check CFS slots on supported firmware. | |

Each plugin works independently. Flashforge Control and Creality Control are available as source code.

## License and attribution

GPL-3.0-only. [License](LICENSE) and [third-party credits](NOTICE.md).

When distributing code, preserve the required notices. Mark and date changes and provide corresponding source when required. This also applies to AI-assisted adaptations. For independent work inspired by the project, I appreciate the optional credit “Inspired by [Creality Control](https://github.com/bloodf/crealitycontrol) by bloodf”. See [AGENTS.md](AGENTS.md).
