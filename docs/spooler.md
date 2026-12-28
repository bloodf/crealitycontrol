# Spooler spools in CFS positions

Creality Control can show which Spoolman spool sits in each physical CFS position. It reads the stock that the [Spooler](https://github.com/bloodf/spooler) plugin already shares inside the same OrcaSlicer, version 0.48.4 or later with the same `spool_source` format. The match is read only. Creality Control never writes to Spoolman, links or unlinks a spool, books filament use, changes the project or a preset, or sends anything to the printer for this feature.

Spooler has no CFS support of its own. The position comes from the Spoolman **Location** field you set by hand, and the slot reading comes from Creality Control.

## Set the location

1. In Creality Control, give each printer a name that no other printer uses, in this plugin, in Kobra Control or U1 Control, or anywhere else in Spoolman. Case and repeated spaces are ignored when names are compared. Creality Control refuses to save a name that matches another saved printer this way, such as `k2   oficina` next to `K2 Oficina`, and keeps the name as you typed it. Printers saved with such names by an earlier version still load unchanged and show no spool until you rename one of them.
2. Set the spool’s location to the exact printer name, one space, `S` and the position number without a leading zero. For a printer named `Workshop K2`, the first slot of unit 1 is `Workshop K2 S1`. `Workshop K2 S01`, `Workshop K2-S1` and `Workshop K2S1` are not read. In Spooler 0.48.4, open **Spools**, open the spool’s actions menu, choose **Move**, type the text in **Location** and choose **Save**. **Edit** > **Location** in Spooler, or the location field in Spoolman, does the same.
3. Number positions by unit, never by order of connection: unit 1 uses S1 to S4, unit 2 uses S5 to S8, unit 3 uses S9 to S12 and unit 4 uses S13 to S16. Position = 4 × (unit − 1) + slot. If unit 2 is missing, unit 3 still starts at S9: its first slot on `Workshop K2` is `Workshop K2 S9`.
4. Give each position to one spool. Spooler does not check for duplicates when you type a location, so clear the label from the previous spool first. Two spools with the same label are both hidden.
5. Open Spooler’s tab so it reads Spoolman. Creality Control shows stock that Spooler read in the last 2 minutes.

To undo, open the spool in **Spools** > **Move**, empty **Location** and choose **Save**. Spooler confirms with “Spool <name> has no location now.” and gives no warning when the spool held an `S` position. The slot stops showing the spool after Spooler’s next Spoolman read.

Spooler 0.48.4 has no Creality printer card and no **Assign spool** button for CFS positions. Typing the location is the only way to link a spool to a CFS position.

When Spooler is running, the CFS panel shows `S1` to `S16` next to each slot and the spool number, name and remaining grams under a matched slot. The external spool is never matched and does not use an S position.

## When no spool is shown

Creality Control hides the spool instead of guessing when:

- Spooler is not running in this OrcaSlicer, is stopped, is not using Spoolman, failed to read it, or shared stock without a valid Spoolman source.
- Spooler has not read Spoolman yet. After Spooler loads or reloads, this takes up to one Spooler heartbeat, about 5 seconds, and the panel says it is waiting. Spooler releases before 0.39.17, or with no readable version, never share stock, so the panel asks you to update Spooler. A newer stock format asks you to update Creality Control.
- Spooler’s last read is more than 120 seconds old, or its list is truncated or in a format this version does not read.
- Another saved printer, or a printer published by another plugin, uses the same name.
- Two spools use the same location, or Spooler lists one spool twice.
- The unit connection is unconfirmed, the unit reports only some slots, the slot is empty or its reading is unconfirmed.
- The spool material and the material the printer reports start with different families, such as PLA and PETG.

The page receives only the spool number, name and remaining grams for matched slots. It never receives the Spoolman address, other spools or locations.

## What other plugins see

Inside the same OrcaSlicer, Creality Control joins the in-memory plugin mesh as `crealitycontrol` and publishes its saved printers. Each entry has the printer name, its address with the port and the connection type (`creality-lan` or `creality-moonraker`). The entry also carries the plugin name and version, a session ID, the start time and the OrcaSlicer process ID. Other plugins in that OrcaSlicer, such as Spooler, Kobra Control or U1 Control, can read it, for example to detect a printer name that is used twice. Creality Control publishes no capabilities, API keys, camera ports, printer status, spools or files. It writes no presence file and sends nothing over the network for the mesh.

## Device tab presets

With the optional [Device tab](device.md#connect-a-saved-printer), the agent can report the filament preset Spooler made for a matched spool, so **Synchronize filament list from AMS** loads it instead of the Generic profile. It uses `<OrcaSlicer data folder>/spooler/profiles.json`, version 1, written by the running Spooler. The spool’s own preset is used first, then its filament’s preset, then the preset ID Spooler lists. This applies only when:

- the active printer preset selects Creality Control LAN for this printer’s address;
- Spooler’s printer label for that preset matches the printer model, or the model and first nozzle size, without ambiguity;
- the slot also has a confirmed Generic material and color.

Otherwise the Generic profile stays. Creality Control never reads Spooler’s settings and never edits presets or Keep Slots Synced.

## Hardware limits

This feature was tested with simulated printers, published CFS samples and the real Spooler plugin. It has not been tested on a Creality printer. Positions follow the unit and slot numbers the printer reports. Creality Hi on Moonraker reports only PLA and PETG material codes, so other materials stay unconfirmed. Check the spool on the printer before slicing.

## Credits

The mesh client is Orca UI Foundation v6.1.1 `python/slim/mesh.py` (MIT). The reader and preset lookup were adapted on 2026-12-28 from U1 Control, Spooler, Kobra Control and Flashforge Control (GPL-3.0-only). Test samples come from jordyke20’s orca-creality-cfs-control and Rui Valim’s orca-creality-cfs-sync (MIT). See [NOTICE.md](../NOTICE.md) and [test fixtures](../tests/fixtures/README.md).
