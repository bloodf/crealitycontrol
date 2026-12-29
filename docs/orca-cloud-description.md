# Orca Cloud description

Listing draft. Images use the default branch. See [release assets](release.md#artwork).

```markdown
Follow a print in OrcaSlicer using Creality LAN or a local Moonraker server. Check the job, temperatures and, on compatible Creality firmware, the optional CFS.

Automated tests cover monitoring, command confirmations and Spooler integration. [Share your experience](https://github.com/bloodf/crealitycontrol/issues) with your printer model and firmware version. Omit addresses, credentials and personal files. Check the printer in person before enabling controls.

[Source and setup guide](https://github.com/bloodf/crealitycontrol)

The images show sample data and an illustration of the Creality K1 Max. Use a trusted local network because the connections are unencrypted.

## Connect a printer

Select **Add printer**. Use a unique printer name across all OrcaSlicer windows and plugins to avoid matching the wrong spool. Enter the private IPv4 address. **Creality LAN** uses the local WebSocket on port 9999 by default. **Moonraker** connects to a separately configured server, typically on port 7125. Save and allow the local connection in OrcaSlicer.

![Adding a local printer](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-01-lan-en.png)

## Follow the job

Check the job, layers, estimated finish and temperature history. Choose **Load history** to search up to 50 recent jobs. Use **Read details** for firmware information and **Load files** to search stored G-code. Set a compatible camera port and choose **Capture snapshot** or **Refresh snapshots while visible**.

![Current print and progress](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-02-status-en.png)

On compatible Creality LAN firmware, select **Start live video** for direct local WebRTC. Use **Zoom 2×** to inspect video or a snapshot. Camera support depends on firmware, network permissions and the OrcaSlicer webview.

## Check the filament

Use **Check sync setup** to check the active preset. Review each suggested profile and any material conflicts before syncing. The external spool is shown separately.

Creality LAN can report CFS materials, colors and remaining amounts. The optional Klipper box extension on Creality Hi can report PLA and PETG over Moonraker. Choose **Read project filaments** to see all CFS positions with the same material and RGB color without changing presets.

![Reported filament slots](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-03-cfs-en.png)

## Confirm each command

Controls start disabled. Choose **Allow print controls** in **Settings** to enable pause, resume and cancel for a printer. Verify the target printer and current file within 20 seconds. Hiding the page cancels the confirmation. Commands require the printer to identify the job. Check the printer before retrying. Compatible builds can monitor saved printers through the crealitycontrol agent in **Device**. **Allow G-code transfer** is separate and off by default. On Moonraker, enable it and restart OrcaSlicer to authorize access to sliced files. **Send** stores a plate without starting or queueing it. Check stored files after an interrupted transfer.

![Confirmation for the selected job](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-04-controls-en.png)

## More plugins by bloodf

[Organizer](https://cloud.orcaslicer.com/p/5bf381fd42d4) · [Embedder](https://cloud.orcaslicer.com/p/58222d4f9e52) · [Print Calculator](https://cloud.orcaslicer.com/p/521c07cf6de2) · [Spooler](https://cloud.orcaslicer.com/p/50c35dcbd6f3) · [Kobra Control](https://cloud.orcaslicer.com/p/59c786285255) · [U1 Control](https://cloud.orcaslicer.com/p/55b8c347d443)

[Flashforge Control](https://cloud.orcaslicer.com/p/56f58e9e5a45)
```
