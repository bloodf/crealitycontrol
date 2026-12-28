# Spooler spools in CFS positions

Creality Control can show which Spoolman spool sits in each physical CFS position. It reads the stock that the [Spooler](https://github.com/bloodf/spooler) plugin already shares inside the same OrcaSlicer, version 0.48.4 or later with the same `spool_source` format. The match is read only. Creality Control never writes to Spoolman, links or unlinks a spool, books filament use, changes the project or a preset, or sends anything to the printer for this feature.

Spooler has no CFS support of its own. The position comes from the Spoolman **Location** field you set by hand, and the slot reading comes from Creality Control.

## Set the location

1. In Creality Control, give each printer a name that no other printer uses, in this plugin, in Kobra Control or U1 Control, or anywhere else in Spoolman. Case and repeated spaces are ignored when names are compared.
2. In Spoolman, edit the spool and set **Location** to the printer name followed by a space and `S` with the position number. For a printer named `Workshop K2`, the first slot of unit 1 is `Workshop K2 S1`.
3. Number positions by unit, never by order of connection: unit 1 uses S1 to S4, unit 2 uses S5 to S8, unit 3 uses S9 to S12 and unit 4 uses S13 to S16. Position = 4 × (unit − 1) + slot. If unit 2 is missing, unit 3 still starts at S9.
4. Open Spooler’s tab so it reads Spoolman. Creality Control shows stock that Spooler read in the last 2 minutes.

When Spooler is running, the CFS panel shows `S1` to `S16` next to each slot and the spool number, name and remaining grams under a matched slot. The external spool is never matched and does not use an S position.

## When no spool is shown

Creality Control hides the spool instead of guessing when:

- Spooler is not running in this OrcaSlicer, is stopped, is not using Spoolman, failed to read it, or shared stock without a valid Spoolman source.
- Spooler’s last read is more than 120 seconds old, or its list is truncated or in a format this version does not read.
- Another saved printer, or a printer published by another plugin, uses the same name.
- Two spools use the same location, or Spooler lists one spool twice.
- The unit connection is unconfirmed, the unit reports only some slots, the slot is empty or its reading is unconfirmed.
- The spool material and the material the printer reports start with different families, such as PLA and PETG.

The page receives only the spool number, name and remaining grams for matched slots. It never receives the Spoolman address, other spools or locations.

## Device tab presets

With the optional [Device tab](device.md#connect-a-saved-printer), the agent can report the filament preset Spooler made for a matched spool, so **Synchronize filament list from AMS** loads it instead of the Generic profile. It uses `<OrcaSlicer data folder>/spooler/profiles.json`, version 1, written by the running Spooler. The spool’s own preset is used first, then its filament’s preset, then the preset ID Spooler lists. This applies only when:

- the active printer preset selects Creality Control LAN for this printer’s address;
- Spooler’s printer label for that preset matches the printer model, or the model and first nozzle size, without ambiguity;
- the slot also has a confirmed Generic material and color.

Otherwise the Generic profile stays. Creality Control never reads Spooler’s settings and never edits presets or Keep Slots Synced.

## Hardware limits

This feature was tested with simulated printers, published CFS samples and the real Spooler plugin. It has not been tested on a Creality printer. Positions follow the unit and slot numbers the printer reports. Creality Hi on Moonraker reports only PLA and PETG material codes, so other materials stay unconfirmed. Check the spool on the printer before slicing.

## Credits

The mesh client is Orca UI Foundation v6.1.1 `python/slim/mesh.py` (MIT). The reader and preset lookup were adapted on 2026-12-28 from U1 Control, Spooler and Kobra Control (GPL-3.0-only). Test samples come from jordyke20’s orca-creality-cfs-control and Rui Valim’s orca-creality-cfs-sync (MIT). See [NOTICE.md](../NOTICE.md) and [test fixtures](../tests/fixtures/README.md).
