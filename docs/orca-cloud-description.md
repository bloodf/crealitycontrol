# Orca Cloud description

Draft for the Creality Control listing. The pictures are hosted on the repository's default branch. See [the asset list](release.md) before publishing.

```markdown
Follow a print in OrcaSlicer using Creality LAN or a local Moonraker server. Check the job, temperatures and, on compatible Creality firmware, the optional CFS.

[Source and setup guide](https://github.com/bloodf/crealitycontrol)

This is a source preview with simulated data and an illustration of the Creality K1 Max. Physical validation is pending. Use a trusted local network because the connections are unencrypted.

## Connect a printer

Select **Add printer**. Enter a name and the private IPv4 address. **Creality LAN** uses the local WebSocket on port 9999 by default. **Moonraker** connects to a separately configured server, typically on port 7125. Save and allow the local connection in OrcaSlicer.

![Adding a local printer](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-01-lan-en.png)

## Follow the job

Check the file, progress and nozzle and bed temperatures. When a compatible camera is available on the same printer IP, set its port and select **Capture snapshot** for one JPEG.

![Current print and progress](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-02-status-en.png)

## Check the filament

The optional CFS view needs Creality LAN and compatible firmware. It shows materials, colors and remaining amounts when reported. Models using different protocols may not connect.

![Reported filament slots](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-03-cfs-en.png)

## Confirm each command

Controls start disabled. Choose **Allow print controls** in **Settings** to enable pause, resume and cancel for a printer. Check the printer and current file within 20 seconds. Commands require the printer to identify the job. Check the printer before retrying. This page cannot start prints or upload files.

![Confirmation for the selected job](https://raw.githubusercontent.com/bloodf/crealitycontrol/main/assets/orca-cloud/crealitycontrol-feature-04-controls-en.png)

## More plugins by bloodf

[Organizer](https://cloud.orcaslicer.com/p/5bf381fd42d4) · [Embedder](https://cloud.orcaslicer.com/p/58222d4f9e52) · [Print Calculator](https://cloud.orcaslicer.com/p/521c07cf6de2) · [Spooler](https://cloud.orcaslicer.com/p/50c35dcbd6f3) · [Kobra Control](https://cloud.orcaslicer.com/p/59c786285255) · [U1 Control](https://cloud.orcaslicer.com/p/55b8c347d443)

Source only · [Flashforge Control](https://github.com/bloodf/flashforgecontrol)
```
