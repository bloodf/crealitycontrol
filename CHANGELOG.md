# Changelog

## Unreleased

- Validate Spooler profiles against the active printer preset, its system root, and the filament presets loaded in OrcaSlicer. Keep Generic for edited nozzle sizes that differ from the root, missing presets, and profiles for a different root that shares the same Spooler label.
- Revalidate queued Device tab statuses against current Spooler assignments and preset IDs. Refresh changed slots without sending obsolete IDs.
- Check per-spool preset IDs against the current filament and printer root. Keep Generic if stock changes before Spooler refreshes the profile map.
- Use Generic when the profile map has per-spool presets and the current spool has no preset for the active nozzle. This also covers swaps between spools of the same filament.
