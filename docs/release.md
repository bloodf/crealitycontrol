# Release, validation and artwork

Version 0.1.0 is an experimental preview. The tests simulate printers and the OrcaSlicer host. They do not establish hardware compatibility.

## First release and registration

1. Review the [build and tests](../README.md#build-and-test) on the intended commit. Run `sh scripts/check-privacy.sh`, `python3 scripts/check_release.py v0.1.0` and `(cd dist && sha256sum -c SHA256SUMS)` after building. Check the [listing draft](orca-cloud-description.md) and [artwork](#artwork).
2. For a new listing leave the Actions variable `ORCA_CLOUD_PUBLISH_URL` unset. Publish the GitHub release for the reviewed tag `v0.1.0` with the experimental warning and notes from [CHANGELOG.md](../CHANGELOG.md). A tag push or draft alone cannot trigger publication.
3. Wait for **Publish release**. It runs CI, attests `crealitycontrol_any.whl` and attaches it and `SHA256SUMS` to GitHub. The first run explicitly skips Orca Cloud without a connected listing. Download both files into one folder and run `sha256sum -c SHA256SUMS` and `gh attestation verify crealitycontrol_any.whl -R bloodf/crealitycontrol`.
4. In the owner's account, open [Plugins > Shared > +](https://cloud.orcaslicer.com/wiki/#plugins-create-a-plugin). Upload the verified `crealitycontrol_any.whl` and enter `0.1.0`. Use the English listing text, the tile PNG and release notes. Review the minimum OrcaSlicer version and visibility. **Create plugin** publishes immediately. **Public plugin** controls discovery in Plugin Hub.
5. Open [Edit plugin > GitHub publishing](https://cloud.orcaslicer.com/wiki/#publish-from-github), connect `bloodf/crealitycontrol` and copy **Release workflow URL for this plugin** into the repository Actions variable `ORCA_CLOUD_PUBLISH_URL`. Use the full plugin-specific URL under `https://api.orcaslicer.com/api/v1/plugin-publish/plugins/`. The old generic endpoint cannot establish a new connection. Do not replay 0.1.0 after registering it.

## Later releases

Use a numeric `vX.Y.Z` tag strictly above the current Cloud version. Match `pyproject.toml`, plugin `VERSION`, UI package and lockfile, and the wheel metadata. Add one `## [X.Y.Z] - YYYY-MM-DD` section with 1–4000 characters of notes. Review the listing separately when the version changes.

Publishing a GitHub release, including a published pre-release, triggers the workflow. The build has read-only repository access. The upload and Cloud jobs run no repository code. They check the transferred wheel against its checksum. The Cloud job sends the same wheel and changelog with a short-lived GitHub OIDC token for `orcacloud`. Only HTTP 201 confirms acceptance. If it fails, check the connection, version and Cloud listing before retrying only the failed job. Existing GitHub assets are never overwritten.

## Before testing a printer

1. Run the [build and tests](../README.md#build-and-test) and `sh scripts/check-privacy.sh` in a clean checkout. Check `dist/SHA256SUMS` against the generated wheel.
2. Install the wheel from a file in OrcaSlicer with the Pages API enabled. Open **Creality Control**. Test both languages, light and dark mode, the smallest expected page width and keyboard navigation.
3. With permission from the operator, connect a test printer on a trusted local network. Decline the first permission prompt and verify recovery. Check that a different saved printer cannot inherit controls or stale data.
4. Check native LAN and Moonraker separately on compatible equipment. Compare the job and temperatures to the printer. Test optional CFS data and manual JPEG capture only where supported. Verify that recovery, missing job identity and a changed job prevent unsafe resume requests.
5. Use an operator-approved, disposable print. Keep controls off until ready. Dismiss a confirmation and let another expire after 20 seconds. Neither should send a command. Verify pause and resume on the intended print. Only test cancellation when explicitly permitted. Check the printer after a lost response before doing anything else.
6. Record model, firmware, OS, OrcaSlicer version, plugin commit and results. Remove addresses, credentials, identifiers, personal filenames and camera images from public reports. A simulated test run cannot confirm hardware behavior.

## Integration checks

- Test the [Device setup](device.md) on a compatible host. Record the original global routing preference and preset. Test a fresh copy with the saved host and port, then a previously bound printer. Verify that **Creality Control LAN** appears under **Plugins** in **Printer Agent**. Restore the original settings after testing. Compare the Page and Device selections, change a saved address, switch devices and disconnect during a refresh. Check that the wrong device never receives status or controls. Confirm that a Pages-only host still opens the dashboard.
- Read files and project filaments, then change the project and read again. Verify that duplicate material and RGB pairs list every physical position. Remove a spool and verify the result updates. Check that no assignments or profiles change. Compare temperature trends with current readings.
- In a disposable project, check [filament sync](device.md#filament-sync) against the printer before applying any changes. Test an empty slot with old RFID data, black PETG, the external spool and a missing first module. Confirm that the host clears disconnected slots. Review any placeholder or default preset before slicing.
- With a compatible camera, test a manual image and opt into automatic snapshots. Hide the page, disconnect and switch jobs. Confirm that an old frame cannot reappear.
- Test native CFS and the optional [Creality Hi extension](moonraker-cfs.md) separately. Check a Moonraker machine without the extension.
- Keep transfer disabled for the first check. With operator permission on an idle test Moonraker server, enable it on one printer, restart and send one plate of a multi-plate project. Compare the uploaded bytes to the selected plate and confirm no print or queue entry. Check cancellation and loss of the response without automatic retries. Verify that a changed API key revokes transfer.
- Check active preset detection with the intended printer, a second printer and conflicting ports. Compare a black PETG profile, conflicting labels, empty positions and the external spool against the hardware.
- With [Spooler](spooler.md) running against a test Spoolman, set one spool's location to `<printer name> S1` and another to a position in a second unit. Check the number, name and grams, a missing unit, two spools at one position, a printer name used twice and Spooler stopping or going stale. Confirm that Spoolman receives no writes and nothing is booked. Restore the original locations afterwards.
- Test **Load history** on both transports, including unavailable history. Check that switching printers clears the results and no history action can start a job.
- On a compatible native printer, verify the first WebRTC frame and motion, zoom, Escape, cancellation, visibility changes and the no-frame timeout. Test JPEG separately. Record platform and codec availability.

## Artwork

The Creality K1 Max is an original Blender illustration based on the printer's appearance. It does not demonstrate hardware compatibility. Product and company names identify the depicted equipment. No endorsement is implied.

| File relative to `assets/` | Use | Size |
|---|---|---|
| `orca-cloud/crealitycontrol-tile.svg` and `-tile.png` | Plugin artwork | SVG and 512 × 512 |
| `orca-cloud/crealitycontrol-main-en.png` | Wide cover | 1600 × 900 |
| `orca-cloud/crealitycontrol-main-square-en.png` | Square cover | 900 × 900 |
| `orca-cloud/crealitycontrol-feature-01-lan-en.png` | Connection | 1600 × 900 |
| `orca-cloud/crealitycontrol-feature-02-status-en.png` | Print status | 1600 × 900 |
| `orca-cloud/crealitycontrol-feature-03-cfs-en.png` | Filament | 1600 × 900 |
| `orca-cloud/crealitycontrol-feature-04-controls-en.png` | Confirmation | 1600 × 900 |
| `readme/crealitycontrol-hero-*.png` | English and Brazilian Portuguese, dark and light | 1600 × 900 |
| `social/crealitycontrol-social-preview-en.png` | Social preview | 1280 × 640 |

After building the UI, run `node ui/artwork.mjs` at the repository root. Chrome captures the compiled page against local fixtures and generates the PNGs and the 40 × 40 icon packaged with the plugin. It does not contact a printer. Rebuild the wheel after changing the icon.

To edit the printer illustration, open [the source scene](../assets/source/k1max.blend) in Blender 5.3. The camera, lights and materials are included. Render a transparent PNG using the saved settings. Crop the image with ImageMagick and regenerate the artwork.

```sh
magick render.png -trim +repage -bordercolor none -border 8 -strip -depth 8 -define png:compression-level=9 assets/source/k1max.png
node ui/artwork.mjs
```

[Orca Cloud description draft](orca-cloud-description.md)
