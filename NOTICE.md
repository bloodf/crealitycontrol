# Credits

Creality Control is an independent OrcaSlicer plugin licensed under GPL-3.0-only.

The offline page uses Vue and [Orca UI Foundation v6.1.1](https://github.com/bloodf/orca-ui-foundation/tree/v6.1.1). Their notices travel inside the wheel.

Protocol references include [Creality Print](https://github.com/CrealityOfficial/CrealityPrint), [Creality LAN for Home Assistant](https://github.com/rathlinus/ha-creality-lan), [Creality K1 API](https://github.com/hurricaneb/creality_k1_api), [Moonraker](https://moonraker.readthedocs.io/en/latest/external_api/printer/) and [Klipper](https://www.klipper3d.org/Status_Reference.html).

The [workflow comparison](docs/device.md) credits the OrcaSlicer host, U1 Control, Kobra Control and community plugin authors. [Protocol sources](docs/compatibility.md) document the evidence used for device behavior.

The [local camera](docs/compatibility.md#local-video) was inspired by Creality Connect by WeLizard and Creality WebRTC Camera by jordyke20. The [print history notes](docs/history.md) credit the protocol references for job records. Ruivalim’s Creality CFS Sync and MzTechnology97’s K2-OpenHost informed the setup guidance.

The [project filament comparison](docs/project.md) was inspired by [Creality CFS Bridge](https://github.com/jscottdouglas/creality-cfs-bridge) by jscottdouglas.

The [Spooler spool match](docs/spooler.md) uses the plugin mesh client from [Orca UI Foundation v6.1.1](https://github.com/bloodf/orca-ui-foundation/tree/v6.1.1) (`python/slim/mesh.py`, MIT, copyright 2026 bloodf), copied unchanged as `crealitycontrol/mesh.py`. On 2026-12-28 its stock reader, location match and preset lookup were adapted from [U1 Control](https://github.com/bloodf/u1control/tree/1321e12636819c150947a26eaf1aeba33626df8d) (`peers.py`, `spoolman.py`), [Spooler v0.48.4](https://github.com/bloodf/spooler/tree/v0.48.4) (`moonraker.py`, `peers.py`; a fork of Spoolio by Dan J Moore, copyright 2026 Dan J Moore, Heitor Ramon Ribeiro and Spooler contributors), [Kobra Control](https://github.com/bloodf/kobracontrol/tree/3dfc5e9600c9d3ecd26fdd5790aa1592884c7861) (`spooler_bridge.py`) and [Flashforge Control](https://github.com/bloodf/flashforgecontrol/tree/529cf9b8cba61346081ddf3911f97c92a1c96101) (`spools.py`, the Spooler version check), all GPL-3.0-only. Later on 2026-12-28 the color check and the rule that a printer label of the model alone never selects a preset were adapted from [Flashforge Control at 052c9ca](https://github.com/bloodf/flashforgecontrol/tree/052c9cacb06e9e8d0b23bf7d73af136b607e09a8) (`spools.py`, GPL-3.0-only). Its color functions `norm_colour`, `to_lab`, `ciede2000` and `delta_e` are copied unchanged from [Orca UI Foundation v6.1.1](https://github.com/bloodf/orca-ui-foundation/tree/v6.1.1) (`python/slim/filmatch.py`, MIT, copyright 2026 bloodf), with that MIT notice kept in `crealitycontrol/spools.py`. The changes are listed in `crealitycontrol/spools.py`.

Per-spool ID validation follows `spooler_filament_id` in [Spooler v0.48.5](https://github.com/bloodf/spooler/tree/v0.48.5) (`plugin/spooler/filament_profiles.py`, GPL-3.0-only).

Test samples were adapted on 2026-12-28 from [orca-creality-cfs-control](https://github.com/jordyke20/orca-creality-cfs-control/tree/4c126ceab5277d2f316dbca22632954756f38c76) by jordyke20 (MIT, copyright 2026 orca-creality-cfs-control contributors) and [orca-creality-cfs-sync](https://github.com/Ruivalim/orca-creality-cfs-sync/tree/3bf8520a5eeb1ba5e73538cbad9262c35ebc0f71) by Rui Valim (MIT, copyright 2026 Rui Valim). Their full license texts are in `tests/fixtures/licenses/` and in the wheel. See [test fixtures](tests/fixtures/README.md).

The printer illustration, editable scene, icon and gallery layouts are original artwork by Heitor Ramon Ribeiro (bloodf), 2026. The dashboard uses simulated data. Creality K1 Max and other product names and marks belong to their respective owners and identify compatible or depicted equipment. This project is independent of the manufacturers.
