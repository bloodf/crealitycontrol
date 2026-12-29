# Print history

Select a saved printer in Overview and choose **Load history**. The panel shows up to 50 recent jobs, with the filename, reported result, start time and print duration when available. Search filters these loaded filenames locally. **Reload history** makes a new request.

History is read-only and uses the saved LAN connection. Requests run only on demand. The plugin shows the base filename and keeps results in page memory until you change printers or leave Overview. It does not save a copy of the history. Jobs in the list cannot be started, repeated, downloaded or deleted from the panel.

## Firmware protocols

- Moonraker uses `GET /server/history/list?limit=51&order=desc`. The additional entry detects whether there are more jobs to display. The endpoint needs the configured Moonraker history component and uses the printer's existing API-key settings. The webview receives no usernames, job IDs, metadata or auxiliary data. [Moonraker history API](https://github.com/Arksine/moonraker/blob/9c550a8f9ae27a8e7df86f3c0c9c5a00f15179a0/docs/external_api/history.md)
- Creality LAN uses `{"method":"get","params":{"reqHistory":1}}` over the saved printer's WebSocket and reads the `historyList` response. Public captures document filenames, starts, durations and the completion flag. Firmware sends the full list in one response, so the existing 256 KiB message limit applies and long histories with thumbnails can exceed it. The webview receives only bounded job summaries, without printer paths, thumbnails, or job IDs. [Ender-3 V3 KE capture](https://github.com/destinal/scribbler/blob/ea48ccf062d4ceb7655ae3c2524dff4ae802e0ba/docs/creality-lan-protocol.md#L96-L125), [K1C capture](https://github.com/AaronFJung/Connect3Dp/blob/0eeccf19131f767e99781580028cf72370c4047b/Research/Creality/CrealityK1C.md#L65-L86), [K2 protocol example](https://github.com/Erinell/Creality-K2-websocket/blob/c1bf222017c8fcfd40415649be46ba9369225fc4/API.md#L206-L239)

Support depends on the firmware. If the endpoint is unavailable or returns an unexpected response, the history panel reports the error while live printer monitoring continues. Automated tests use simulated transports and published protocol examples.
