# Creality Control in OrcaSlicer

## Connect a saved printer

The plugin page works without changing how OrcaSlicer sends prints. For the native **Device** tab, use a build with the [printer agent API](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/plugin/pluginTypes/printerAgent/PrinterAgentPluginCapability.cpp#L180-L222). These directions follow the OrcaSlicer 2.5.4 source. Verify the controls in your build before sending anything.

1. Enable the plugin and add the printer on its page. Verify the name, address and live status on a trusted LAN.
2. In **Preferences** under **Developer** and **Experimental Features**, find **Use printer agents instead of print hosts**. This [global preference](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/slic3r/GUI/Preferences.cpp#L2365-L2375) is [off by default](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/libslic3r/AppConfig.cpp#L724-L728). Enable it only if you want to route jobs for non-Bambu printers through agents. It also affects your other printers. Leave it off to keep classic print-host uploads. The [development build](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/Operations/PreferenceOps.cpp#L618-L626) uses the same option.
3. Edit a copy of a compatible printer preset in Advanced mode. In **Basic information**, find the **Advanced** section and open [**Printer Agent**](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/slic3r/GUI/Tab.cpp#L5559-L5582). Under [**Plugins**](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/slic3r/GUI/Field.cpp#L2103-L2126), choose **Creality Control LAN**. Save the copy. This sets `printer_agent` to `crealitycontrol`. If the preset already has a `print_host`, check that its address and port match the saved printer.
4. Select the printer in [**Device**](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/slic3r/GUI/MainFrame.cpp#L1687-L1722). **Device (Web)** opens the printer's web interface. The plugin page and the [device picker](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/DeviceCore/DevManager.cpp#L728-L857) keep separate selections. Verify both before acting. The plugin announces only saved printers. Manual connection by address requires one matching saved endpoint and a successful read.
5. Check the job state, progress and temperatures against the machine. The plugin page contains camera snapshots, file browsing, [project filament comparison](project.md) and confirmed pause, resume and cancel. Those controls are disabled by default.

If the agent is missing, check that the plugin and its printer connection are enabled, then reopen the printer settings. If your build lacks this option, use the plugin page. To undo the test, select the original preset and restore the previous global preference. The plugin never edits either setting.

Adding a saved address connects over the LAN. Account pairing, unpairing and certificate validation are unavailable. The agent reports these operations as unsupported and keeps the saved printer unchanged.

## Filament sync

1. Wait for current readings from a connected CFS unit on native LAN or a supported Creality Hi Moonraker setup. Check that the saved printer in **Device** matches the machine at your bench. Use the dashboard for a [read-only comparison](project.md) with the current project.
2. To change project filaments, use OrcaSlicer’s [**Synchronize filament list from AMS**](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/Plater.cpp#L3946-L3953) control if available. That [tooltip](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/slic3r/GUI/Plater.cpp#L3370) also applies to other supported material systems. Review the physical positions, colors and proposed profiles before slicing. Match each group to the physical module. A missing first module does not turn CFS 2 into CFS 1 in the plugin’s report.
3. Verify any gaps against the machine. A blank position may mean missing data. OrcaSlicer can preserve project settings or [substitute Generic PLA in mapping mode](https://github.com/OrcaSlicer/OrcaSlicer/blob/74449c731fb5ebcbb13dd950aa2016feef83a76c/src/libslic3r/PresetBundle.cpp#L4810-L4833) when a profile is missing. Never use that substitution as evidence of a loaded spool. Cancel or correct a mismatch.

The printer agent uses OrcaSlicer’s [subscription mode](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/plugin/pluginTypes/printerAgent/PrinterAgentPluginCapability.cpp#L25-L32). It sends positions, colors and occupancy in the [status message](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/Utils/MoonrakerPrinterAgent.cpp#L687-L805). The host [reads the slot addresses](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/DeviceCore/DevFilaSystem.cpp#L947-L984) and [builds the filament list](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/Plater.cpp#L6261-L6335). A loaded spool can have a color and no preset. Preset IDs come from the [Orca filament library](https://github.com/OrcaSlicer/OrcaSlicer/tree/ba137e1af129c2656effad2d6590147526a517e1/resources/profiles/OrcaFilamentLibrary/filament). No temperatures, remaining weight or spool identity are inferred.

The plugin never applies presets, assigns project filaments to hardware or writes to the printer’s material station. See the [supported reports and limits](compatibility.md#filament-slots).

## Sending one plate

**Send** is available only for a configured Moonraker printer. The native Creality WebSocket connection has no file transfer here. **Print** and stored-file start are unavailable on both connections.

1. In **Settings**, select the Moonraker printer and enable **Allow G-code transfer**. Restart OrcaSlicer. The plugin requests read access under the host's temporary `orcaslicer_model` folder. Declining a permission can stop plugin loading. Changing the endpoint or API key turns transfer off for that printer.
2. Check the printer selected in **Device** and choose a single sliced plate. The agent checks the saved target, connection and file list. The host's `verify_job` probe reads status without opening a file.
3. Use [OrcaSlicer's Send action](https://github.com/OrcaSlicer/OrcaSlicer/blob/ba137e1af129c2656effad2d6590147526a517e1/src/slic3r/GUI/Jobs/SendJob.cpp#L217-L322). For a 3MF the plugin reads the selected `Metadata/plate_<number>.gcode` member. An unspecified plate is accepted only if there is exactly one G-code member. The input archive limit is 512 MiB and the selected G-code limit is 256 MiB.
4. Look for the stored file in **Load files**. The remote basename contains the sanitized project name and a random suffix. The upload requests `print=false`, includes a SHA-256 checksum and checks the returned name, root, size and both print flags. A timeout, cancellation or disconnect may leave a file on the server. Inspect storage before another attempt. There is no automatic retry or cleanup.

The host and printer must support the [documented paths and responses](compatibility.md). A working file list alone does not guarantee upload permission.

## Related OrcaSlicer projects

[U1 Control](https://github.com/bloodf/u1control) and [Kobra Control](https://github.com/bloodf/kobracontrol) informed the separate Page and Device capabilities, printer selection and command checks. [Orca UI Foundation](https://github.com/bloodf/orca-ui-foundation/tree/v6.1.1) supplies the shared interface. The following projects informed the workflow review. Hardware results reported by their authors apply to their own implementations.

| Reference | Workflow examined | Scope in Creality Control |
|---|---|---|
| [heydemoura/creality-orca-integration](https://github.com/heydemoura/creality-orca-integration/tree/d52bb6ce25e1e14b2e7c50c9cfbaf1ae5443317f) | Native CFS trays and material editing | Read-only slot telemetry and project comparison. No writes to printer or presets. |
| [Ruivalim/orca-creality-cfs-sync](https://github.com/Ruivalim/orca-creality-cfs-sync/tree/3bf8520a5eeb1ba5e73538cbad9262c35ebc0f71) | Creality Hi CFS from Klipper | [Optional box telemetry](moonraker-cfs.md), without writing Moonraker's database. |
| [jordyke20/orca-creality-cfs-control](https://github.com/jordyke20/orca-creality-cfs-control/tree/4c126ceab5277d2f316dbca22632954756f38c76) | K2 Pro CFS state and control | Read reported CFS data. No loading, ejection or material edits. |
| [jordyke20/orca-creality-webrtc-camera](https://github.com/jordyke20/orca-creality-webrtc-camera/tree/e36533026ac21e97c1fbe327fb1439772542c7d0) | WebRTC and Fluidd on compatible firmware | JPEG snapshots only. A WebRTC-only camera needs another client. |
| [NokoLiko/k2purge_plugin](https://github.com/NokoLiko/k2purge_plugin/tree/e7189b1489c703e7a5f4f059c84284bd60c23b91) | K2 Pro purge reduction | No change to slicing, tool changes, purge amounts or transferred G-code. |
| [itsJaCaL/orca-plugins](https://github.com/itsJaCaL/orca-plugins/tree/bd11f8c377ab9ee5adb77acceb88e6f195821049) | Creality Cloud browser, uploader and profile bridge | Local connections only. No cloud login, cloud upload or profile import. |

The automated checks use simulated devices. Complete the [operator checklist](release.md) on a compatible OrcaSlicer build and printer before relying on these workflows.
