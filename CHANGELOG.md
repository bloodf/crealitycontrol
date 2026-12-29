# Changelog

## [0.1.1] - 2026-12-28

- Protect saved printers across windows with a file lock and a revision check. If settings changed, reload them and ask the operator to repeat the change.
- Recheck the saved printer and permission before preparing and sending a command. Removing the printer or revoking permission invalidates pending confirmations.
- Keep the Generic filament profile when the installed preset reports a different `filament_id` from Spooler, including for the selected preset.
- Explain why printer names must be unique across all OrcaSlicer windows and plugins. Remind operators to check the target printer before enabling controls or transfers.
- Show the sample age and clear the connection indicator, live temperatures, CFS positions and print actions when the page is hidden or a reading reaches 30 seconds. File list errors leave status updates running.
- Dismiss pending confirmations when the page is hidden, including preparations that finish after the page is visible again.

## [0.1.0] - 2026-12-28

**Creality Control** monitors Creality LAN and Moonraker printers in OrcaSlicer. Automated tests cover monitoring and command confirmations. Use a trusted LAN and keep controls disabled until you can check the printer in person. [Send feedback](https://github.com/bloodf/crealitycontrol/issues).

- Use the same new icon in the OrcaSlicer tab, the dashboard and the plugin gallery.
- Monitor the current job and temperatures over Creality LAN or Moonraker. Check optional CFS slots against project filaments and read Spooler stock.
- Review recent jobs and camera images on compatible firmware. Print controls and Moonraker file transfer require separate opt-ins. Sending a file does not start a print.

### Spooler preset checks

- Validate Spooler profiles against the active printer preset, its system root, and the filament presets loaded in OrcaSlicer. Keep Generic for edited nozzle sizes that differ from the root, missing presets, and profiles for a different root that shares the same Spooler label.
- Revalidate queued Device tab statuses against current Spooler assignments and preset IDs. Refresh changed slots without sending obsolete IDs.
- Check per-spool preset IDs against the current filament and printer root. Keep Generic if stock changes before Spooler refreshes the profile map.
- Use Generic when the profile map has per-spool presets and the current spool has no preset for the active nozzle. This also covers swaps between spools of the same filament.
