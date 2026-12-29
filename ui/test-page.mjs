import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright-core';

const html = await readFile(new URL('./dist/index.html', import.meta.url), 'utf8');
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || (process.platform === 'darwin' ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : '/usr/bin/google-chrome'),
  args: ['--use-mock-keychain', '--password-store=basic'],
});
try {
  const page = await browser.newPage({ viewport: { width: 920, height: 760 }, colorScheme: 'dark' });
  const external = [];
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const url = route.request().url();
    if (url === 'http://example.test/') return route.fulfill({ contentType: 'text/html', body: html });
    if (url === 'http://example.test/pt') {
      return route.fulfill({ contentType: 'text/html', body: html.replace('lang="en"', 'lang="pt-BR"') });
    }
    external.push(url);
    return route.abort();
  });
  await page.addInitScript(() => {
    const second = { id: 'two', label: 'Moonraker bench', protocol: 'moonraker', port: 7125, camera_port: 0, has_key: true, enabled: false, send_enabled: false };
    let receive;
    let selected = '';
    let pending;
    let offline = false;
    const devices = [];
    const attempts = [];
    const failures = new Map();
    let elapsed = 3680;
    let state = 'printing';
    let remaining = 125;
    let deferLive = false;
    let deferredLive;
    let peer;
    let frame;
    const rtc = { offers: 0, answers: 0, closed: 0 };
    // The camera is a synthetic video track. No media permissions or network.
    window.RTCPeerConnection = class {
      constructor(options) {
        rtc.options = options;
        peer = this;
        this.iceGatheringState = 'complete';
      }
      addTransceiver(kind, options) { rtc.transceiver = { kind, ...options }; }
      async createOffer() { rtc.offers++; return { type: 'offer', sdp: 'local-video' }; }
      async setLocalDescription(offer) { this.localDescription = offer; }
      async setRemoteDescription(answer) {
        rtc.answers++;
        rtc.answer = answer;
        this.track = document.createElement('canvas').captureStream(0).getVideoTracks()[0];
        this.ontrack({ track: this.track });
      }
      close() { rtc.closed++; this.track?.stop(); }
    };
    HTMLVideoElement.prototype.play = async () => {};
    HTMLVideoElement.prototype.requestVideoFrameCallback = callback => { frame = callback; return 1; };
    HTMLVideoElement.prototype.cancelVideoFrameCallback = () => { frame = undefined; };
    let deferCamera = false;
    let deferredCamera;
    let deferHistory = false;
    let deferredHistory;
    let deferType, deferred;
    let revision = 0;
    let host = '192.168.2.100';
    window.testBridge = {
      defer(type) { deferType = type; },
      release() { deferred(); deferred = undefined; },
      renameOther() { second.label = 'Changed elsewhere'; revision++; },
      replaceTarget(label, address) {
        host = address;
        Object.assign(second, { label, enabled: false, send_enabled: false });
        revision++;
      },
      target() { return { ...second, host, revision: String(revision) }; },
      offline(value) { offline = value; },
      restart() { elapsed = 1; },
      timing(value, seconds) { state = value; remaining = seconds; },
      deferLive() { deferLive = true; },
      releaseLive() { deferredLive?.(); deferredLive = undefined; },
      frame() { frame?.(); },
      rtc() { return { ...rtc, awaitingFrame: !!frame }; },
      disconnect() { peer.connectionState = 'failed'; peer.onconnectionstatechange(); },
      fail(type, code) { failures.set(type, code); },
      count(type) { return attempts.filter(attempt => attempt.type === type).length; },
      last(type) { return attempts.findLast(attempt => attempt.type === type)?.args; },
      hidden(value) {
        Object.defineProperty(document, 'hidden', { configurable: true, value });
        document.dispatchEvent(new Event('visibilitychange'));
      },
      deferCamera() { deferCamera = true; },
      releaseCamera() { deferredCamera?.(); deferredCamera = undefined; },
      deferHistory() { deferHistory = true; },
      releaseHistory() { deferredHistory?.(); deferredHistory = undefined; },
    };
    window.orca = {
      onMessage(callback) { receive = callback; },
      postMessage({ type, id, args }) {
        attempts.push({ type, args });
        const mutation = ['save', 'remove', 'select', 'controls', 'send_settings'].includes(type);
        const config = () => ({ printers: devices, selected, revision: String(revision) });
        const printer = devices.find(device => device.id === args.device);
        let result;
        let error = failures.get(type);
        failures.delete(type);
        if (mutation && !error) {
          if (args.revision !== String(revision)) error = 'config_changed';
          else revision++;
        }
        if (!error) switch (type) {
          case 'config': result = config(); break;
          case 'save':
            if (args.device) Object.assign(printer, { label: args.label });
            else {
              devices.push({ id: 'one', label: args.label, protocol: 'native', port: 9999, camera_port: 8080, has_key: false, enabled: false, send_enabled: false }, second);
              selected = 'one';
            }
            result = config();
            break;
          case 'select': selected = args.device; result = config(); break;
          case 'status':
            if (offline) error = 'offline';
            else result = {
              state, job: 'gear.gcode', progress: 42,
              temps: { nozzle: [205, 210], bed: [58, 60], chamber: [37, null] },
              boxes: [{ id: 0, connected: true, temperature: 27, humidity: 32, slots: [
                { id: 0, state: 1, name: '', type: 'PETG', color: '#4477ee', percent: 65, profile: { status: 'matched', name: 'Generic PETG @System', material: 'PETG' } },
                { id: 1, state: 2, name: 'ABS', type: 'PLA', color: '#eeeeee', percent: 80, profile: { status: 'conflict' } },
                { id: 3, state: 0, name: '', type: '', color: '', percent: null }
              ].map(slot => ({ ...slot, ...window.spoolerView?.slots?.[slot.id] })) }, ...(window.extraBoxes || [])],
              spooler: window.spoolerView?.summary ?? { state: 'absent' },
              external: printer.protocol === 'native' ? { state: 1, type: 'TPU', name: 'TPU 95A', color: '#eedd77', percent: 77 } : null,
              timing: { elapsed_seconds: elapsed, remaining_seconds: remaining, current_layer: 4, total_layers: 24 },
              diagnostics: { state_message: 'Stepper sensors ready', job_message: 'Layer change', error_code: '42' },
              actions: printer.enabled ? ['pause', 'cancel'] : []
            };
            break;
          case 'info': result = { model: 'K2 Pro', hostname: 'test-bench', firmware_version: '1.2.3', state: 'ready', state_message: 'Firmware ready' }; break;
          case 'files':
            result = { truncated: true, files: [
              { path: 'frame.gcode', size_bytes: 1024, modified_at: null },
              { path: 'parts/cover & plate.gcode', size_bytes: 2_100_000, modified_at: 1700000000 },
              { path: 'subdir/a-very-long-filename-without-breakpoints-that-must-wrap-even-on-narrow-webviews.gcode', size_bytes: null, modified_at: null },
            ] };
            break;
          case 'history':
            result = { truncated: printer.protocol === 'native', jobs: [
              { name: printer.protocol === 'native' ? 'native-frame.gcode' : 'moon-frame.gcode', state: 'complete', started_at: 1700000000, duration_seconds: 95 },
              { name: 'cover & plate.gcode', state: 'historyFailed', started_at: null, duration_seconds: null },
            ] };
            break;
          case 'metadata':
            if (printer.protocol !== 'moonraker' || args.path !== 'parts/cover & plate.gcode') throw Error('wrong file target');
            result = { path: args.path, estimated_seconds: 3700, total_layers: 45, filament_mm: 1234, slicer: 'OrcaSlicer' };
            break;
          case 'project': result = { status: 'ok', slots: [
            { slot: 1, material: 'ASA', color: '#3366FF' },
            { slot: 2, material: ' petg ', color: '#4477EE' },
            { slot: 3, material: 'PETG', color: '#000000' },
            { slot: 4, material: 'PLA', color: '#EEEEEE' },
            { slot: 5, material: 'TPU', color: '#EEDD77' },
            { slot: 6, material: 'PETG', color: '' },
          ] }; break;
          case 'sync_status': result = printer.protocol === 'native' ? 'syncMatch' : 'syncMismatch'; break;
          case 'live': result = { type: 'answer', sdp: 'printer-video' }; break;
          case 'camera': result = { jpeg: document.createElement('canvas').toDataURL('image/jpeg').split(',')[1] }; break;
          case 'controls': printer.enabled = args.enabled; result = config(); break;
          case 'send_settings':
            if (printer.protocol !== 'moonraker' || typeof args.enabled !== 'boolean') throw Error('wrong send setting');
            printer.send_enabled = args.enabled;
            result = config();
            break;
          case 'prepare':
            pending = { token: 'fake-ticket', label: printer.label, job: 'gear.gcode', action: args.action };
            result = pending;
            break;
          case 'run':
            if (!pending || args.token !== pending.token || args.device !== selected) throw Error('wrong target or token');
            pending = undefined;
            result = {};
            break;
          case 'dismiss': pending = undefined; result = {}; break;
          case 'remove': devices.splice(devices.indexOf(printer), 1); selected = devices[0]?.id ?? ''; result = config(); break;
          default: throw Error('unexpected bridge request');
        }
        if (error === 'disconnect') throw Error('disconnected');
        if (['partial', 'badPrinter', 'badSelection', 'duplicate'].includes(error)) {
          result = structuredClone(config());
          if (error === 'partial') result = { revision: String(revision) };
          if (error === 'badPrinter') result.printers[0].enabled = 'false';
          if (error === 'badSelection') result.selected = 'missing';
          if (error === 'duplicate') result.printers.push(result.printers[0]);
          error = undefined;
        }
        const reply = () => receive(structuredClone({ type: 'reply', id, result, error }));
        if (type === deferType) {
          deferType = undefined;
          deferred = reply;
        } else if (type === 'live' && deferLive) {
          deferLive = false;
          deferredLive = reply;
        } else if (type === 'camera' && deferCamera) {
          deferCamera = false;
          deferredCamera = reply;
        } else if (type === 'history' && deferHistory) {
          deferHistory = false;
          deferredHistory = reply;
        } else setTimeout(reply, 0);
      }
    };
  });
  const button = (name) => page.getByRole('button', { name, exact: true });
  const dialog = page.getByRole('dialog');
  const count = (type) => page.evaluate((name) => window.testBridge.count(name), type);
  const last = (type) => page.evaluate((name) => window.testBridge.last(name), type);
  const fail = (type, code) => page.evaluate(([name, key]) => window.testBridge.fail(name, key), [type, code]);
  const noOverflow = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  // A matched spool's grams stay on one line with their unit, and the slot title text is one flex item.
  const spoolLayout = async (name) => {
    await page.evaluate(spoolName => {
      window.spoolerView = { summary: { state: 'ok', age: 1, unplaced: 0 }, slots: { 0: { spool: { id: 34, name: spoolName, grams: 455 } } } };
    }, name);
    await page.clock.runFor(5_020);
    await page.getByText(`#34 · ${name} · 455 g`, { exact: true }).waitFor();
    const size = page.viewportSize();
    for (const width of [920, 360, 320]) {
      await page.setViewportSize({ width, height: size.height });
      assert.deepEqual(await page.evaluate(() => ({
        titles: [...document.querySelectorAll('.cfs .slot-title')].every(title =>
          [...title.childNodes].every(node => node.nodeType !== Node.TEXT_NODE || !node.textContent.trim())),
        grams: [...document.querySelectorAll('.cfs .spool')].map(spool => {
          const walker = document.createTreeWalker(spool, NodeFilter.SHOW_TEXT);
          let text = walker.nextNode();
          while (text && !text.textContent.includes('455')) text = walker.nextNode();
          const range = document.createRange();
          range.setStart(text, text.textContent.indexOf('455'));
          range.setEnd(text, text.textContent.length);
          return new Set([...range.getClientRects()].map(rect => Math.round(rect.top))).size;
        }),
      })), { titles: true, grams: [1] }, `spool layout at ${width} px`);
      assert.equal(await noOverflow(), true);
    }
    await page.setViewportSize(size);
  };
  // Colour swatches keep the printer's fill and 12 px size; the outline uses the control border token and
  // reaches 3:1 against the slot card (WCAG 2.2, 1.4.11), so near-black and near-white fills stay visible.
  const swatches = theme => page.evaluate(() => {
    const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    const rgba = color => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); return [...ctx.getImageData(0, 0, 1, 1).data]; };
    const lum = color => rgba(color).slice(0, 3).map(v => v / 255).map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
      .reduce((sum, v, n) => sum + v * [0.2126, 0.7152, 0.0722][n], 0);
    const probe = document.createElement('i');
    probe.style.color = 'var(--oui-control-border)';
    document.body.append(probe);
    const token = getComputedStyle(probe).color;
    probe.remove();
    return [...document.querySelectorAll('.slot-title i')].map(swatch => {
      const style = getComputedStyle(swatch), box = swatch.getBoundingClientRect();
      let card = swatch.parentElement;
      while (card.parentElement && rgba(getComputedStyle(card).backgroundColor)[3] < 255) card = card.parentElement;
      const [a, b] = [lum(style.borderTopColor), lum(getComputedStyle(card).backgroundColor)];
      return style.borderTopColor === token && style.borderTopWidth === '1px' && box.width === 12 && box.height === 12
        && style.backgroundColor === swatch.style.backgroundColor && (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) >= 3;
    });
  }).then(checks => assert.ok(checks.length > 1 && checks.every(Boolean), `swatch outlines in ${theme}: ${checks}`));
  await page.clock.install();
  await page.goto('http://example.test/');
  await page.waitForFunction(() => document.documentElement.dataset.orcaUiTheme === 'dark');
  assert.equal(await page.locator('html').getAttribute('data-orca-ui-accent'), 'teal');
  await button('Add printer').click();
  await page.getByText(/unique printer name across all OrcaSlicer windows and plugins/).waitFor();
  await page.getByLabel('Printer name').fill('Bench printer');
  await page.getByLabel('Local IPv4 address').fill('192.168.2.100');
  await button('Save printer').click();
  await page.getByText('gear.gcode', { exact: true }).waitFor();
  await page.getByText('PETG', { exact: true }).waitFor();
  await page.getByText('Generic PETG @System', { exact: true }).waitFor();
  await page.getByText(/Name and type disagree/).waitFor();
  await page.getByText('External spool', { exact: true }).waitFor();
  await page.locator('.external').getByText('TPU 95A').waitFor();
  await swatches('dark');
  assert.equal(await page.locator('.cfs').getByText('TPU 95A').count(), 0);
  assert.equal(await count('sync_status'), 0);
  await button('Check sync setup').click();
  await page.getByText(/The active preset matches this printer/).waitFor();
  assert.deepEqual(await last('sync_status'), { device: 'one' });
  const finish = page.locator('.timing time');
  const updateTiming = async (state, seconds) => {
    await page.evaluate(([state, seconds]) => window.testBridge.timing(state, seconds), [state, seconds]);
    await page.clock.runFor(5_020);
  };
  await finish.waitFor();
  await updateTiming('paused', 125);
  assert.equal(await finish.count(), 0);
  await updateTiming('printing', 0);
  assert.equal(await finish.count(), 0);
  await updateTiming('printing', 86400);
  assert.equal(await finish.evaluate(time => {
    const date = new Date(time.dateTime);
    return time.textContent === date.toLocaleString('en', { hour: 'numeric', minute: '2-digit', day: 'numeric', month: 'short' });
  }), true);
  await updateTiming('printing', 125);
  await page.getByText('CFS unit 1', { exact: true }).waitFor();
  await page.getByText('Empty', { exact: true }).waitFor();
  assert.equal(await page.locator('.cfs li').last().locator('i, small').count(), 0);
  assert.equal(await page.locator('.spooler').count(), 0);
  assert.equal(await page.locator('.cfs .slot-title').filter({ hasText: 'S1' }).count(), 0);
  await page.evaluate(() => {
    window.spoolerView = { summary: { state: 'ok', age: 3, unplaced: 1 }, slots: {
      0: { spool: { id: 12, name: 'Matte Black', grams: 742 } }, 1: { spool_state: 'mismatch' } } };
  });
  await page.clock.runFor(5_020);
  await page.getByText('#12 · Matte Black · 742 g', { exact: true }).waitFor();
  await page.getByText('Spool hidden: its material differs from the slot reading.').waitFor();
  await page.getByText(/Spooler stock from Spoolman\. Read only/).waitFor();
  await page.getByText('Some spools name a position this printer did not report.').waitFor();
  await page.getByText(/“Bench printer S1” to “Bench printer S16”.*must be unique in Spoolman.*external spool is not matched/).waitFor();
  assert.equal(await page.locator('.cfs .slot-title').first().textContent(), 'Slot 1 · S1');
  assert.equal(await page.locator('.cfs .slot-title').last().textContent(), 'Slot 4 · S4');
  await spoolLayout('Creality Hyper PLA Graphite Grey');
  await page.evaluate(() => { window.spoolerView.slots[1] = { spool_state: 'colour' }; });
  await page.clock.runFor(5_020);
  await page.getByText('Spool hidden: its color is clearly different from the slot reading.').waitFor();
  assert.equal(await page.getByText('Spool hidden: its material differs from the slot reading.').count(), 0);
  await page.evaluate(() => { window.spoolerView = { summary: { state: 'stale', age: 400 } }; });
  await page.clock.runFor(5_020);
  await page.getByText(/more than 2 minutes old/).waitFor();
  assert.equal(await page.getByText('#12 · Matte Black · 742 g').count(), 0);
  assert.equal(await page.getByText(/Spool hidden/).count(), 0);
  await page.evaluate(() => { window.spoolerView = undefined; });
  await page.clock.runFor(5_020);
  await page.locator('.spooler').waitFor({ state: 'detached' });
  await page.getByText('4 / 24', { exact: true }).waitFor();
  await page.getByText('Stepper sensors ready', { exact: true }).waitFor();
  await page.getByText('Printer error 42', { exact: true }).waitFor();
  assert.equal(await count('files'), 0);
  assert.equal(await count('history'), 0);
  await button('Load history').click();
  await page.getByText('native-frame.gcode', { exact: true }).waitFor();
  assert.deepEqual(await last('history'), { device: 'one', retry: true });
  const historySearch = page.getByLabel('Search history by filename');
  await historySearch.fill('COVER &');
  await page.getByText('cover & plate.gcode', { exact: true }).waitFor();
  assert.equal(await page.getByText('native-frame.gcode', { exact: true }).count(), 0);
  await historySearch.fill('missing');
  await page.getByText('No filenames match this filter.').waitFor();
  assert.equal(await count('history'), 1);
  await fail('history', 'unavailable');
  await button('Reload history').click();
  await page.getByRole('alert').getByText('The printer rejected the request', { exact: false }).waitFor();
  await page.getByText('Connected · Creality LAN').waitFor();
  assert.equal(await count('project'), 0);
  await button('Read project filaments').click();
  await page.getByText('ASA', { exact: true }).waitFor();
  assert.deepEqual(await last('project'), { device: 'one' });
  assert.equal(await page.getByText('ASA', { exact: true }).locator('..').locator('i').evaluate(node => node.style.backgroundColor), 'rgb(51, 102, 255)');
  const comparisons = page.locator('.slots').last().locator('li small:last-child');
  const noMatch = 'No confirmed exact match';
  assert.deepEqual(await comparisons.allTextContents(), [
    noMatch, 'Same material and RGB · CFS unit 1 · Slot 1', noMatch, noMatch, noMatch, 'Insufficient data',
  ]);
  await page.evaluate(() => {
    const black = { state: 1, type: 'PETG', color: '#000000', profile: { status: 'matched', name: 'Generic PETG @System', material: 'PETG' } };
    window.extraBoxes = [
      { id: 1, connected: true, slots: [{ ...black, id: 3 }] },
      { id: 2, connected: false, slots: [{ ...black, id: 0 }] },
      { id: 3, connected: true, slots: [
        { ...black, id: 0, state: 2 },
        { ...black, id: 1, profile: { status: 'matched', name: 'Generic PETG HF @System', material: 'PETG HF' } },
        { ...black, id: 2, state: 0 },
      ] },
    ];
  });
  await page.clock.runFor(5_020);
  assert.equal(await comparisons.nth(2).textContent(), 'Same material and RGB · CFS unit 2 · Slot 4, CFS unit 4 · Slot 1');
  await page.evaluate(() => { window.extraBoxes = []; window.testBridge.hidden(true); });
  assert.equal(await comparisons.filter({hasText: 'Insufficient data'}).count(), 6);
  await page.evaluate(() => window.testBridge.hidden(false));
  await page.getByText('Same material and RGB · CFS unit 1 · Slot 1').waitFor();
  assert.equal(await comparisons.nth(2).textContent(), noMatch);
  assert.equal(await count('project'), 1);
  await button('Read details').click();
  await page.getByText('K2 Pro', { exact: true }).waitFor();
  assert.deepEqual(await last('info'), { device: 'one', retry: true });
  await button('Load files').click();
  await page.getByText('Showing the first 200 G-code files.').waitFor();
  assert.equal(await page.getByRole('button', { name: /File details/ }).count(), 0);
  assert.equal(await button('Pause print').count(), 0);
  assert.equal(await page.locator('img.mark').evaluate(img => img.complete && img.naturalWidth > 0), true);

  const select = page.getByLabel('Printer', { exact: true });
  await fail('select', 'storage');
  await select.selectOption('two');
  await page.getByRole('alert').getByText('Could not read', { exact: false }).waitFor();
  assert.equal(await select.inputValue(), 'one');

  await button('Settings').click();
  const controls = page.getByRole('checkbox', { name: /Allow print controls/ });
  const sendSetting = page.getByRole('checkbox', { name: /Allow G-code transfer/ });
  assert.equal(await sendSetting.count(), 0);
  await page.getByText(/firmware.*Verify the target printer before enabling controls or file transfer/).waitFor();
  await fail('controls', 'storage');
  await controls.click();
  await page.getByRole('alert').waitFor();
  assert.equal(await controls.isChecked(), false);
  await controls.click();
  await page.waitForFunction(() => [...document.querySelectorAll('input[type=checkbox]')].some(input => input.checked));
  await page.getByRole('button', { name: 'Remove printer · Bench printer' }).click();
  await dialog.waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Close');
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(await count('remove'), 0);

  await button('Overview').click();
  await button('Pause print').click();
  await dialog.getByText('Bench printer · gear.gcode').waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Close');
  assert.equal(await count('run'), 0);
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(await count('dismiss'), 1);
  assert.equal(await count('run'), 0);
  await page.waitForFunction(() => document.activeElement.textContent.trim() === 'Pause print');

  await button('Pause print').click();
  await dialog.waitFor();
  await page.clock.fastForward(20_001);
  await dialog.waitFor({ state: 'hidden' });
  await page.getByRole('alert').getByText('Confirmation expired', { exact: false }).waitFor();
  assert.equal(await count('dismiss'), 2);
  assert.equal(await count('run'), 0);

  const noCurrentSample = async () => {
    assert.equal(await page.locator('.connected, .cfs, .external, .trend').count(), 0);
    assert.doesNotMatch(await page.locator('.temps').textContent(), /°C/);
    assert.equal(await button('Pause print').count(), 0);
    assert.ok(await button('Capture snapshot').isDisabled());
    assert.equal(await finish.count(), 0);
  };
  await button('Pause print').click();
  await dialog.waitFor();
  await page.evaluate(() => window.testBridge.hidden(true));
  await dialog.waitFor({ state: 'hidden' });
  await noCurrentSample();
  assert.equal(await count('dismiss'), 3);
  await page.evaluate(() => window.testBridge.hidden(false));
  await page.clock.runFor(5_020);
  await button('Pause print').waitFor();
  assert.equal(await dialog.count(), 0);

  // A reply from a hidden generation cannot open a dialog, even after showing again.
  for (const showBeforeReply of [false, true]) {
    const before = await count('dismiss');
    await page.evaluate(() => window.testBridge.defer('prepare'));
    await button('Pause print').click();
    await page.evaluate(show => {
      window.testBridge.hidden(true);
      if (show) window.testBridge.hidden(false);
      window.testBridge.release();
    }, showBeforeReply);
    await page.waitForFunction(n => window.testBridge.count('dismiss') === n + 1, before);
    if (!showBeforeReply) await page.evaluate(() => window.testBridge.hidden(false));
    await page.clock.runFor(5_020);
    await button('Pause print').waitFor();
    assert.equal(await dialog.count(), 0);
    assert.equal(await count('run'), 0);
  }

  // A late status from a previous visibility cycle must not restore old actions.
  const beforeDelayedStatus = await count('status');
  await page.evaluate(() => window.testBridge.defer('status'));
  await page.clock.runFor(5_020);
  assert.equal(await count('status'), beforeDelayedStatus + 1);
  await page.evaluate(() => {
    window.testBridge.hidden(true);
    window.testBridge.hidden(false);
    window.testBridge.release();
  });
  await noCurrentSample();
  await page.clock.runFor(5_020);
  await button('Pause print').waitFor();

  await fail('files', 'offline');
  await button('Load files').click();
  await page.getByRole('alert').getByText(/Printer files · Printer did not answer/).waitFor();
  const beforePoll = await count('status');
  await page.clock.runFor(5_020);
  assert.ok(await count('status') > beforePoll);
  assert.equal(await page.locator('.connected').count(), 1);
  assert.ok(await button('Pause print').isEnabled());
  await page.locator('.connection small').getByText(/Sample age/).waitFor();

  // Simulate a suspended clock while a secondary request prevents polling.
  await page.evaluate(() => window.testBridge.defer('files'));
  await button('Load files').click();
  await page.clock.setSystemTime(await page.evaluate(() => Date.now() + 31_000));
  await page.clock.runFor(1_100);
  await noCurrentSample();
  await page.getByText(/Outdated reading/).waitFor();
  assert.match(await page.locator('.connection small').textContent(), /Sample age · 3[1-9]/);
  await page.evaluate(() => window.testBridge.release());
  await page.clock.runFor(5_020);
  await button('Pause print').waitFor();

  await fail('run', 'job_changed');
  await button('Cancel print').click();
  await dialog.getByRole('button', { name: 'Confirm', exact: true }).click();
  await page.getByRole('alert').getByText('The printer job or available actions changed', { exact: false }).waitFor();
  assert.equal(await count('run'), 1);
  await button('Pause print').click();
  await dialog.getByRole('button', { name: 'Confirm', exact: true }).click();
  await page.getByRole('status').getByText('Command sent.', { exact: false }).waitFor();
  assert.equal(await count('run'), 2);

  await button('Capture snapshot').click();
  const photo = page.getByRole('img', { name: 'Camera snapshot' });
  await photo.waitFor();
  const checkZoom = async () => {
    const zoom = button('Zoom 2×');
    await zoom.press('Enter');
    await page.locator('.viewfinder.zoomed:focus').waitFor();
    assert.equal(await zoom.getAttribute('aria-pressed'), 'true');
    await page.keyboard.press('Escape');
    assert.equal(await zoom.getAttribute('aria-pressed'), 'false');
    assert.equal(await zoom.evaluate(node => node === document.activeElement), true);
  };
  await checkZoom();
  const startLive = button('Start live video');
  const stopLive = button('Stop live video');
  const rtc = () => page.evaluate(() => window.testBridge.rtc());
  const play = async () => {
    await startLive.click();
    await page.waitForFunction(() => window.testBridge.rtc().awaitingFrame);
    await page.evaluate(() => window.testBridge.frame());
    await page.getByText('Live video', { exact: true }).waitFor();
  };
  assert.equal(await count('live'), 0);
  await play();
  assert.equal(await photo.count(), 0);
  assert.equal(await button('Capture snapshot').count(), 0);
  assert.deepEqual(await last('live'), { device: 'one', sdp: 'local-video', retry: true });
  assert.deepEqual(await rtc(), {
    options: { iceServers: [] }, transceiver: { kind: 'video', direction: 'recvonly' },
    offers: 1, answers: 1, answer: { type: 'answer', sdp: 'printer-video' }, closed: 0, awaitingFrame: true,
  });
  await checkZoom();
  await page.clock.runFor(10_000);
  await page.evaluate(() => window.testBridge.frame());
  await page.clock.runFor(10_000);
  await stopLive.waitFor();
  await page.clock.runFor(5_050);
  const noFrames = page.getByText(/Video stopped or no frames arrived/);
  await noFrames.waitFor();
  assert.equal((await rtc()).awaitingFrame, false);
  assert.equal(await page.locator('video').evaluate(video => video.srcObject), null);
  await page.clock.runFor(15_020);
  assert.equal(await count('live'), 1);
  await startLive.click();
  await page.clock.runFor(15_020);
  await noFrames.waitFor();
  await fail('live', 'liveInvalid');
  await startLive.click();
  await page.getByText(/did not return a compatible local video session/).waitFor();
  await page.getByText('Connected · Creality LAN').waitFor();
  await play();
  await page.evaluate(() => window.testBridge.disconnect());
  await page.getByText(/Cannot open the local video feed/).waitFor();
  await play();
  await stopLive.click();
  assert.equal((await rtc()).closed, 5);
  await page.evaluate(() => window.testBridge.deferLive());
  await startLive.click();
  await stopLive.waitFor();
  const beforeAnswer = await rtc();
  await page.evaluate(() => window.testBridge.hidden(true));
  await page.evaluate(() => window.testBridge.releaseLive());
  assert.equal((await rtc()).answers, beforeAnswer.answers);
  assert.equal(await finish.count(), 0);
  assert.ok(await startLive.isDisabled());
  assert.ok(await button('Capture snapshot').isDisabled());
  const beforeShow = await count('status');
  await page.evaluate(() => window.testBridge.hidden(false));
  assert.ok(await count('status') > beforeShow);
  await page.clock.runFor(5_020);
  await play();
  await button('Pause print').click();
  assert.equal((await rtc()).awaitingFrame, false);
  await dialog.getByRole('button', { name: 'Close', exact: true }).click();
  await button('Capture snapshot').click();
  await photo.waitFor();
  const auto = page.getByRole('checkbox', { name: 'Refresh snapshots while visible' });
  await auto.check();
  const cameraBefore = await count('camera');
  await page.clock.runFor(10_020);
  assert.ok(await count('camera') >= cameraBefore + 2);
  await page.getByRole('img', { name: /Nozzle · Recent readings/ }).waitFor();
  await page.evaluate(() => window.testBridge.restart());
  await page.clock.runFor(5_020);
  assert.equal(await auto.isChecked(), false);
  assert.equal(await photo.count(), 0);
  await auto.check();
  await page.evaluate(() => window.testBridge.deferCamera());
  const beforeDeferred = await count('camera');
  await page.clock.runFor(5_020);
  assert.equal(await count('camera'), beforeDeferred + 1);
  await page.evaluate(() => window.testBridge.hidden(true));
  await page.evaluate(() => window.testBridge.releaseCamera());
  assert.equal(await auto.isChecked(), false);
  assert.equal(await photo.count(), 0);
  const hiddenCameraCount = await count('camera');
  await page.clock.runFor(5_020);
  assert.equal(await count('camera'), hiddenCameraCount);
  await page.evaluate(() => window.testBridge.hidden(false));
  await fail('camera', 'camera_unavailable');
  await auto.check();
  await page.clock.runFor(5_020);
  await page.getByRole('alert').getByText('Could not capture a JPEG snapshot', { exact: false }).waitFor();
  assert.equal(await auto.isChecked(), false);
  assert.equal(await photo.count(), 0);
  await auto.check();
  await page.evaluate(() => window.testBridge.offline(true));
  await page.clock.runFor(5_020);
  await page.getByRole('alert').getByText('Printer did not answer', { exact: false }).waitFor();
  assert.equal(await finish.count(), 0);
  assert.equal(await auto.isChecked(), false);
  assert.equal(await photo.count(), 0);
  assert.equal(await button('Pause print').count(), 0);
  await page.evaluate(() => window.testBridge.offline(false));
  await button('Refresh').click();
  await page.getByText('gear.gcode', { exact: true }).waitFor();
  await button('Capture snapshot').click();
  await photo.waitFor();
  await auto.check();
  await button('Pause print').click();
  assert.equal(await auto.isChecked(), false);
  assert.equal(await photo.count(), 0);
  await dialog.getByRole('button', { name: 'Close', exact: true }).click();
  await auto.check();
  await page.evaluate(() => window.testBridge.deferHistory());
  await button('Load history').click();
  await page.getByText('Loading print history…', { exact: true }).waitFor();
  const statusDuringHistory = await count('status');
  await page.clock.runFor(5_020);
  assert.ok(await count('status') > statusDuringHistory);
  await play();
  await select.selectOption('two');
  await page.getByText('Connected · Moonraker').waitFor();
  assert.equal((await rtc()).awaitingFrame, false);
  assert.equal(await startLive.count(), 0);
  assert.equal(await page.locator('.external').count(), 0);
  await button('Check sync setup').click();
  await page.getByText(/The active preset points to another printer/).waitFor();
  await page.evaluate(() => window.testBridge.releaseHistory());
  assert.equal(await page.getByText('native-frame.gcode', { exact: true }).count(), 0);
  assert.equal(await historySearch.count(), 0);
  await button('Load history').click();
  await page.getByText('moon-frame.gcode', { exact: true }).waitFor();
  assert.deepEqual(await last('history'), { device: 'two', retry: true });
  assert.equal(await photo.count(), 0);
  assert.equal(await button('Pause print').count(), 0);
  assert.equal(await page.getByText('K2 Pro', { exact: true }).count(), 0);
  await button('Load files').click();
  const filter = page.getByLabel('Filter by filename');
  await filter.fill('nonexistent');
  await page.getByText('No filenames match this filter.').waitFor();
  await filter.fill('COVER &');
  await page.getByRole('button', { name: 'File details · parts/cover & plate.gcode' }).click();
  await page.getByText('OrcaSlicer', { exact: true }).waitFor();
  assert.deepEqual(await last('metadata'), { device: 'two', path: 'parts/cover & plate.gcode', retry: true });
  await button('Settings').click();
  await sendSetting.waitFor();
  await page.getByText(/restart OrcaSlicer to authorize reading sliced files/).waitFor();
  // A delayed conflict must not leave a second click available on the old target.
  const target = () => page.evaluate(() => window.testBridge.target());
  const review = button('I reviewed the printer settings');
  async function finishReview() {
    await review.waitFor();
    await review.dispatchEvent('click', { detail: 2 });
    assert(await controls.isDisabled() && await sendSetting.isDisabled());
    assert(await button('Edit printer').first().isDisabled() && await button('Add printer').isDisabled());
    await review.click();
    assert(await controls.isEnabled() && await sendSetting.isEnabled());
  }
  for (const type of ['controls', 'send_settings']) {
    const label = 'Fast replacement ' + type;
    const writes = await count('controls') + await count('send_settings');
    await page.evaluate(label => window.testBridge.replaceTarget(label, '192.168.2.110'), label);
    await (type === 'controls' ? controls : sendSetting).dblclick({ delay: 50 });
    await page.locator('.saved').getByText(label, { exact: true }).waitFor();
    await finishReview();
    assert.equal(await count('controls') + await count('send_settings'), writes + 1);
    assert.equal((await target()).enabled || (await target()).send_enabled, false);
  }
  for (const [index, type] of ['controls', 'send_settings', 'save'].entries()) {
    const shown = await target();
    const label = 'Replacement ' + index;
    const host = '192.168.2.' + (101 + index);
    const reads = await count('config');
    const writes = await count(type);
    if (type === 'save') {
      await button('Edit printer').nth(1).click();
      await page.getByLabel('Printer name').fill('Stale edit');
    }
    await page.evaluate(([type, label, host]) => {
      window.testBridge.replaceTarget(label, host);
      window.testBridge.defer(type);
    }, [type, label, host]);
    if (type === 'controls') await fail('config', 'busy');
    if (type === 'save') await button('Save printer').click();
    else await (type === 'controls' ? controls : sendSetting).dblclick({ delay: 50 });
    assert.equal((await last(type)).revision, shown.revision);
    await page.clock.runFor(20_250);
    assert.equal(await count('config'), reads + 1);
    if (type === 'controls') {
      assert.equal(await button('Settings').isDisabled(), true);
      assert.equal(await controls.count(), 0);
      await page.evaluate(() => window.testBridge.release());
      assert.equal(await button('Settings').isDisabled(), true);
      await button('Refresh').click();
    } else if (type === 'send_settings') {
      await page.evaluate(() => window.testBridge.release());
    } // Drop the save reply entirely.
    await page.locator('.saved').getByText(label, { exact: true }).waitFor();
    assert.equal(await button('Save printer').count(), 0);
    assert.equal(await controls.isChecked(), false);
    assert.equal(await sendSetting.isChecked(), false);
    assert.equal(await count(type), writes + 1);
    assert.deepEqual(await target(), { ...shown, host, label, revision: String(Number(shown.revision) + 1) });
    await finishReview();
    console.log(type, 'timeout: replaced target, no replay, both permissions off');
  }
  await page.evaluate(() => window.testBridge.defer('controls'));
  await fail('controls', 'unexpected');
  await fail('config', 'partial');
  await controls.click();
  await page.clock.runFor(20_250);
  await button('Refresh').waitFor();
  assert(await button('Settings').isDisabled());
  assert.equal(await controls.count(), 0);
  await page.evaluate(() => window.testBridge.release());
  await button('Refresh').click();
  await finishReview();
  for (const failure of ['unexpected', 'disconnect', 'partial', 'badPrinter', 'badSelection', 'duplicate']) {
    const beforeUnknown = await count('config');
    await fail('controls', failure);
    await controls.click();
    await page.getByRole('alert').getByText(/change could not be confirmed/).waitFor();
    assert.equal(await count('config'), beforeUnknown + 1);
    assert.equal(await controls.isChecked(), false);
    await finishReview();
  }
  const reviewed = await target();
  await fail('send_settings', 'storage');
  await sendSetting.click();
  await page.getByRole('alert').waitFor();
  assert.equal(await sendSetting.isChecked(), false);
  await sendSetting.click();
  await page.waitForFunction(() => !!document.querySelector('[aria-describedby~="send-help"]:checked'));
  assert.deepEqual(await last('send_settings'), { device: 'two', enabled: true, revision: reviewed.revision });
  assert.equal(await controls.isChecked(), false);
  await button('Overview').click();
  await select.selectOption('one');
  await button('Pause print').waitFor();
  assert.equal(await auto.isChecked(), false);

  await button('Settings').click();
  await button('Edit printer').nth(1).click();
  const key = page.getByLabel('Moonraker API key (optional)');
  assert.equal(await key.inputValue(), '');
  const clearKey = page.getByRole('checkbox', { name: 'Remove saved API key' });
  await key.fill('simulated-key');
  await clearKey.check();
  assert.equal(await key.inputValue(), '');
  assert.equal(await key.isDisabled(), true);
  await clearKey.uncheck();
  await key.fill('simulated-key');
  await fail('save', 'storage');
  await button('Save printer').click();
  await page.getByRole('alert').waitFor();
  assert.equal(await key.inputValue(), '');
  await button('Back').click();
  await button('Edit printer').nth(1).click();
  await page.evaluate(() => window.testBridge.renameOther());
  await fail('save', 'config_changed');
  const beforeConflict = await count('config');
  const beforeSave = await count('save');
  await button('Save printer').click();
  await page.getByRole('alert').getByText(/changed in another window.*repeat your change/).waitFor();
  await page.getByText('Changed elsewhere', { exact: true }).waitFor();
  assert.equal(await count('config'), beforeConflict + 1);
  assert.equal(await count('save'), beforeSave + 1);
  assert.equal(await key.count(), 0);

  await page.setViewportSize({ width: 320, height: 720 });
  await page.evaluate(() => document.documentElement.style.setProperty('--orca-bg', 'rgb(245 248 247)'));
  await page.clock.fastForward(3000);
  await page.waitForFunction(() => document.documentElement.dataset.orcaUiTheme === 'light');
  assert.equal(await noOverflow(), true);
  await page.getByLabel('Language').selectOption('pt-BR');
  await page.getByText(/em todas as janelas e plugins do OrcaSlicer/).waitFor();
  await page.getByText(/firmware.*Confira a impressora de destino antes de ativar os comandos ou o envio/).waitFor();
  await button('Revisei as configurações da impressora').click();
  await button('Visão geral').click();
  await page.getByText('Trabalho atual', { exact: true }).waitFor();
  await page.getByText('Unidade CFS 1', { exact: true }).waitFor();
  await page.getByText('Carretel externo', { exact: true }).waitFor();
  await swatches('light');
  await page.getByText('Término previsto', { exact: true }).waitFor();
  await page.getByText(/Nome e tipo divergem/).waitFor();
  await page.evaluate(() => {
    window.spoolerView = { summary: { state: 'ok', age: 1, unplaced: 0 }, slots: {
      0: { spool: { id: 123456, name: 'Filamento com um nome muito longo que precisa quebrar em telas estreitas', grams: 1000 } },
      1: { spool_state: 'ambiguous' } } };
  });
  await page.clock.runFor(5_020);
  await page.getByText(/#123456 · Filamento com um nome muito longo/).waitFor();
  await page.getByText('Carretel oculto: vários carretéis usam esta localização.').waitFor();
  await page.getByText(/Localização dele no Spoolman como “Bench printer S1”.*único no Spoolman/).waitFor();
  assert.equal(await noOverflow(), true);
  await spoolLayout('Creality Hyper PLA Cinza Grafite');
  await page.evaluate(() => { window.spoolerView.slots[1] = { spool_state: 'colour' }; });
  await page.clock.runFor(5_020);
  await page.getByText('Carretel oculto: a cor é claramente diferente da leitura da posição.').waitFor();
  assert.equal(await noOverflow(), true);
  assert.equal(await page.locator('.cfs .slot-title').first().textContent(), 'Posição 1 · S1');
  await page.evaluate(() => { window.spoolerView = undefined; });
  await button('Verificar sincronização').click();
  await page.getByText(/O perfil ativo corresponde a esta impressora/).waitFor();
  await page.evaluate(() => { window.RTCPeerConnection = undefined; });
  await button('Iniciar vídeo ao vivo').click();
  await page.getByText(/Esta janela do OrcaSlicer não recebe vídeo/).waitFor();
  await page.getByText('Vazio', { exact: true }).waitFor();
  await button('Carregar histórico').click();
  await page.getByLabel('Buscar no histórico por nome de arquivo').waitFor();
  await button('Listar arquivos').click();
  await page.getByText('Exibindo os primeiros 200 arquivos G-code.').waitFor();
  await button('Ler filamentos do projeto').click();
  await page.getByText('ASA', { exact: true }).waitFor();
  await page.getByText('Mesmo material e RGB · Unidade CFS 1 · Posição 1').waitFor();
  assert.equal(await page.locator('.slots .slot-title').evaluateAll(labels =>
    labels.length > 0 && labels.every(label => label.offsetHeight < 2 * parseFloat(getComputedStyle(label).fontSize))
  ), true);
  assert.equal(await noOverflow(), true);
  await button('Cancelar impressão').click();
  await dialog.getByText('Confirme o comando de impressão', { exact: true }).waitFor();
  assert.equal(await noOverflow(), true);
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });

  await page.goto('http://example.test/pt');
  await page.emulateMedia({ colorScheme: 'light' });
  await page.evaluate(() => document.documentElement.style.setProperty('--orca-bg', '#202528'));
  await page.clock.fastForward(3000);
  await page.waitForFunction(() => document.documentElement.dataset.orcaUiTheme === 'dark');
  await page.getByText('Conecte uma impressora Creality', { exact: true }).waitFor();
  assert.equal(await noOverflow(), true);
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
  console.log('Offline Chrome passed. Verified en and pt-BR, dark/light at 320 px, configuration conflicts, hidden confirmations, sample expiry, file errors, command and setting rollbacks, read-only history, details and project filaments, Spooler spools by CFS position with one-line grams and slot titles at 920, 360 and 320 px, 3:1 swatch outlines in both themes, and opt-in camera lifetime.');
} finally {
  await browser.close();
}
