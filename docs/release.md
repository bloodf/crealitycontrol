# Validation and artwork

This repository publishes source and artwork. Its CI verifies the build and runs tests with simulated printers. It does not tag, upload a release or publish to Orca Cloud.

## Before testing a printer

1. Run the [build and tests](../README.md#build-and-test) and `sh scripts/check-privacy.sh` in a clean checkout. Check `dist/SHA256SUMS` against the generated wheel.
2. Install the wheel from a file in OrcaSlicer with the Pages API enabled. Open **Creality Control**. Test both languages, light and dark mode, the smallest expected page width and keyboard navigation.
3. With permission from the operator, connect a test printer on a trusted local network. Decline the first permission prompt and verify recovery. Check that a different saved printer cannot inherit controls or stale data.
4. Check native LAN and Moonraker separately on compatible equipment. Compare the job and temperatures to the printer. Test optional CFS data and manual JPEG capture only where supported. Verify that recovery, missing job identity and a changed job prevent unsafe resume requests.
5. Use an operator-approved, disposable print. Keep controls off until ready. Dismiss a confirmation and let another expire after 20 seconds. Neither should send a command. Verify pause and resume on the intended print. Only test cancellation when explicitly permitted. Check the printer after a lost response before doing anything else.
6. Record model, firmware, OS, OrcaSlicer version, plugin commit and results. Remove addresses, credentials, identifiers, personal filenames and camera images from public reports. A simulated test run cannot confirm hardware behavior.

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
