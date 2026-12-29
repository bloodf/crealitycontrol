# Changelog

## [0.1.0] - 2026-12-28

**First experimental preview.** Tests use simulated printers and a simulated OrcaSlicer host. Installation in OrcaSlicer and operation on real printers remain unverified. Use a trusted LAN and keep print controls disabled until you can check the printer in person.

- Use the same new icon in the OrcaSlicer tab, the dashboard and the plugin gallery.
- Monitor the current job and temperatures over Creality LAN or Moonraker. Check optional CFS slots against project filaments and read Spooler stock.
- Review recent jobs and camera images on compatible firmware. Print controls and Moonraker file transfer require separate opt-ins. Sending a file does not start a print.

### Spooler preset checks

- Validate Spooler profiles against the active printer preset, its system root, and the filament presets loaded in OrcaSlicer. Keep Generic for edited nozzle sizes that differ from the root, missing presets, and profiles for a different root that shares the same Spooler label.
- Revalidate queued Device tab statuses against current Spooler assignments and preset IDs. Refresh changed slots without sending obsolete IDs.
- Check per-spool preset IDs against the current filament and printer root. Keep Generic if stock changes before Spooler refreshes the profile map.
- Use Generic when the profile map has per-spool presets and the current spool has no preset for the active nozzle. This also covers swaps between spools of the same filament.
