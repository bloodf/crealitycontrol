# Spooler spools in CFS positions

Creality Control can show which Spoolman spool sits in each physical CFS position. It reads the stock that the [Spooler](https://github.com/bloodf/spooler) plugin already shares inside the same OrcaSlicer, version 0.48.4 or later with the same `spool_source` format. The match is read only. Creality Control never writes to Spoolman, links or unlinks a spool, books filament use, changes the project or a preset, or sends anything to the printer for this feature.

Spooler has no CFS support of its own. The position comes from the Spoolman **Location** field you set by hand, and the slot reading comes from Creality Control.

## Set the location

1. Use a unique printer name across all OrcaSlicer windows and plugins and in Spoolman. The plugin mesh cannot detect duplicates in other processes. A duplicate can show the wrong spool. Case and repeated spaces are ignored when names are compared. Creality Control refuses to save a name that matches another saved printer this way, such as `k2   oficina` next to `K2 Oficina`, and keeps the name as you typed it. Printers saved with such names by an earlier version still load unchanged and show no spool until you rename one of them.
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
- The spool’s color is clearly different from the color the printer reports. See [Colors](#colors).

## Colors

Color only hides a spool. It never chooses one, never moves a spool to another position and never counts as proof that the right spool is loaded. Creality Control compares colors with the rule Flashforge Control uses: CIEDE2000 above 15 means clearly different.

- The printer’s color comes from the slot reading. The native LAN CFS report uses `#0RRGGBB`, and Creality Hi on Moonraker reports `0RRGGBB`. Both become `#RRGGBB`.
- The spool’s color is Spoolman’s filament color as Spooler shares it, `RRGGBB` or `RRGGBBAA`. The alpha (transparency) digits are ignored, so a clear or translucent spool is compared by its RGB value.
- A multicolor spool lists several colors. It is hidden only when every one of them is clearly different from the slot.
- A spool with no color, a color that is not 6 or 8 hexadecimal digits, or a slot whose firmware sent no usable color, has nothing to compare. The spool is still matched by location and material, as before. Without a slot color, the Device tab keeps the slot without a preset.

For example, a grey `#808080` spool whose location names a slot that reports purple `#7A2BD0` is hidden with “Spool hidden: its color is clearly different from the slot reading.”, and the Device tab keeps the Generic profile for that slot. Two spools of the same material and similar color that swap positions are not detected. Only the location you set, or RFID on the printer, can tell them apart.

The page receives only the spool number, name and remaining grams for matched slots. It never receives the Spoolman address, other spools or locations.

## What other plugins see

Inside the same OrcaSlicer, Creality Control joins the in-memory plugin mesh as `crealitycontrol` and publishes its saved printers. Each entry has the printer name, its address with the port and the connection type (`creality-lan` or `creality-moonraker`). The entry also carries the plugin name and version, a session ID, the start time and the OrcaSlicer process ID. Other plugins in that OrcaSlicer, such as Spooler, Kobra Control or U1 Control, can read it, for example to detect a printer name that is used twice. Creality Control publishes no capabilities, API keys, camera ports, printer status, spools or files. It writes no presence file and sends nothing over the network for the mesh.

## Device tab presets

With the optional [Device tab](device.md#connect-a-saved-printer), the agent can report the filament preset Spooler made for a matched spool, so **Synchronize filament list from AMS** loads it instead of the Generic profile. It uses `<OrcaSlicer data folder>/spooler/profiles.json`, version 1, written by the running Spooler. In per-spool mode, the agent uses only the map entry for the current spool and printer label. A spool with no entry for the active nozzle uses Generic. In per-filament mode, the agent looks up the filament’s shared preset. This applies only when:

- the active printer preset selects Creality Control LAN for this printer’s address;
- Spooler’s printer label names one preset for the system root’s model and first nozzle size, such as `Creality Hi 0.4`. The active printer preset must have the same first nozzle size as its root;
- for a preset made per spool, its ID matches Spooler’s ID for the current filament, system root and spool. Stale or legacy entries that cannot prove this binding use Generic while the spool’s profile is unavailable;
- OrcaSlicer has loaded the named Spooler preset, marks it compatible with the active printer preset, and lists only that root in the filament preset’s compatible printers;
- if OrcaSlicer exposes the installed preset’s `filament_id`, it matches the ID published by Spooler, including when that preset is selected;
- the spool is shown in the CFS panel for that slot, so the location, material and color checks above passed;
- the slot also has a confirmed Generic material and color.

Otherwise the Generic profile stays. This covers a user copy of a 0.4 mm preset edited to 0.6 mm, a missing filament preset, and a label pointing to another root with the same model and nozzle. Only affected slots fall back. Spooler 0.48.4 and 0.48.5 add the nozzle size to their labels only when they know two or more printer presets of the same model. A model-only label, such as `Creality Hi`, still uses Generic.

OrcaSlicer can switch printer presets without reconnecting the Device tab or asking for `pushall`. Creality Control checks the active printer and the filament collection on the UI thread as it delivers status. It drops a status queued for a previous preset, root or nozzle and refreshes it for the active one. OrcaSlicer builds without the UI queue or preset collection API deliver status with Generic profiles. If OrcaSlicer omits `filament_id`, the agent uses the ID from `profiles.json` after the other checks pass. A conflicting ID keeps the Generic profile. Creality Control never reads Spooler’s settings and never edits presets or Keep Slots Synced.

If the spool or preset ID for a CFS position changes while a status waits in the UI queue, that slot uses Generic until the next status. Other valid slots keep their presets. If the profile file has changed and the worker has yet to read it, the agent holds back the queued status and refreshes it immediately on the worker.

## Slot identification

Automated tests pair the Spooler plugin with simulated printers and published CFS samples. Positions follow the unit and slot numbers the printer reports. Creality Hi on Moonraker reports only PLA and PETG material codes, so other materials stay unconfirmed. Check the spool on the printer before slicing.

## Credits

The mesh client is Orca UI Foundation v6.1.1 `python/slim/mesh.py` (MIT). The reader and preset lookup were adapted on 2026-12-28 from U1 Control, Spooler, Kobra Control and Flashforge Control (GPL-3.0-only). The color check and the rule that a model-only label never counts come from Flashforge Control at 052c9ca. The color functions (`norm_colour`, `to_lab`, `ciede2000`, `delta_e`) were copied through it from Orca UI Foundation v6.1.1 `python/slim/filmatch.py` (MIT). Test samples come from jordyke20’s orca-creality-cfs-control and Rui Valim’s orca-creality-cfs-sync (MIT). See [NOTICE.md](../NOTICE.md) and [test fixtures](../tests/fixtures/README.md).
