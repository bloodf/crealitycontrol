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
    const second = { id: 'two', label: 'Moonraker bench', protocol: 'moonraker', port: 7125, camera_port: 0, has_key: true, enabled: false };
    let receive;
    let selected = '';
    let pending;
    let offline = false;
    const devices = [];
    const attempts = [];
    const failures = new Map();
    window.testBridge = {
      offline(value) { offline = value; },
      fail(type, code) { failures.set(type, code); },
      count(type) { return attempts.filter(attempt => attempt === type).length; }
    };
    window.orca = {
      onMessage(callback) { receive = callback; },
      postMessage({ type, id, args }) {
        attempts.push(type);
        const config = () => ({ printers: devices, selected });
        const printer = devices.find(device => device.id === args.device);
        let result;
        let error = failures.get(type);
        failures.delete(type);
        if (!error) switch (type) {
          case 'config': result = config(); break;
          case 'save':
            if (args.device) Object.assign(printer, { label: args.label });
            else {
              devices.push({ id: 'one', label: args.label, protocol: 'native', port: 9999, camera_port: 8080, has_key: false, enabled: false }, second);
              selected = 'one';
            }
            result = config();
            break;
          case 'select': selected = args.device; result = config(); break;
          case 'status':
            if (offline) error = 'offline';
            else result = {
              state: 'printing', job: 'gear.gcode', progress: 42,
              temps: { nozzle: [205, 210], bed: [58, 60], chamber: [37, null] },
              boxes: [{ id: 0, temperature: 27, humidity: 32, slots: [
                { id: 0, name: '', type: 'PETG', color: '#4477ee', percent: 65 },
                { id: 1, name: '', type: 'PLA', color: '#eeeeee', percent: 80 }
              ] }],
              actions: printer.enabled ? ['pause', 'cancel'] : []
            };
            break;
          case 'camera': result = { jpeg: document.createElement('canvas').toDataURL('image/jpeg').split(',')[1] }; break;
          case 'controls': printer.enabled = args.enabled; result = config(); break;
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
        setTimeout(() => receive(structuredClone({ type: 'reply', id, result, error })), 0);
      }
    };
  });
  const button = (name) => page.getByRole('button', { name, exact: true });
  const dialog = page.getByRole('dialog');
  const count = (type) => page.evaluate((name) => window.testBridge.count(name), type);
  const fail = (type, code) => page.evaluate(([name, key]) => window.testBridge.fail(name, key), [type, code]);
  const noOverflow = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await page.goto('http://example.test/');
  await page.waitForFunction(() => document.documentElement.dataset.orcaUiTheme === 'dark');
  assert.equal(await page.locator('html').getAttribute('data-orca-ui-accent'), 'teal');
  await button('Add printer').click();
  await page.getByLabel('Printer name').fill('Bench printer');
  await page.getByLabel('Local IPv4 address').fill('192.168.2.100');
  await button('Save printer').click();
  await page.getByText('gear.gcode', { exact: true }).waitFor();
  await page.getByText('PETG', { exact: true }).waitFor();
  assert.equal(await button('Pause print').count(), 0);
  assert.equal(await page.locator('img.mark').evaluate(img => img.complete && img.naturalWidth > 0), true);

  const select = page.getByLabel('Printer', { exact: true });
  await fail('select', 'storage');
  await select.selectOption('two');
  await page.getByRole('alert').getByText('Could not read', { exact: false }).waitFor();
  assert.equal(await select.inputValue(), 'one');

  await button('Settings').click();
  const controls = page.getByRole('checkbox', { name: /Allow print controls/ });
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

  await page.clock.install();
  await button('Pause print').click();
  await dialog.waitFor();
  await page.clock.fastForward(20_001);
  await dialog.waitFor({ state: 'hidden' });
  await page.getByRole('alert').getByText('Confirmation expired', { exact: false }).waitFor();
  assert.equal(await count('dismiss'), 2);
  assert.equal(await count('run'), 0);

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
  await page.evaluate(() => window.testBridge.offline(true));
  await button('Refresh').click();
  await page.getByRole('alert').getByText('Printer did not answer', { exact: false }).waitFor();
  assert.equal(await photo.count(), 0);
  assert.equal(await button('Pause print').count(), 0);
  await page.evaluate(() => window.testBridge.offline(false));
  await button('Refresh').click();
  await page.getByText('gear.gcode', { exact: true }).waitFor();
  await button('Capture snapshot').click();
  await photo.waitFor();
  await select.selectOption('two');
  await page.getByText('Connected · Moonraker').waitFor();
  assert.equal(await photo.count(), 0);
  assert.equal(await button('Pause print').count(), 0);
  await select.selectOption('one');
  await button('Pause print').waitFor();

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

  await page.setViewportSize({ width: 320, height: 720 });
  await page.evaluate(() => document.documentElement.style.setProperty('--orca-bg', 'rgb(245 248 247)'));
  await page.clock.fastForward(3000);
  await page.waitForFunction(() => document.documentElement.dataset.orcaUiTheme === 'light');
  assert.equal(await noOverflow(), true);
  await page.getByLabel('Language').selectOption('pt-BR');
  await button('Visão geral').click();
  await page.getByText('Trabalho atual', { exact: true }).waitFor();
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
  console.log('Offline Chrome passed. Verified en and pt-BR, host dark/light, 320 px layout, rollbacks, command dialogs and recovery.');
} finally {
  await browser.close();
}
