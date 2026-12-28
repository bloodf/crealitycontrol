<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue';
import mark from '../../assets/orca-cloud/crealitycontrol-tile.svg?inline';
import { request } from './bridge';
import { translate } from './strings';

type Printer = { id: string; label: string; protocol: string; port: number; camera_port: number; has_key: boolean; enabled: boolean };
type Config = { printers: Printer[]; selected: string };
type Slot = { id: number; type: string; name: string; color: string; percent: number | null };
type Status = { state: string; job: string; progress: number | null; temps: Record<string, [number | null, number | null]>;
  boxes: { id: number; temperature: number | null; humidity: number | null; slots: Slot[] }[]; error_code: string; actions?: string[] };
type Ticket = { token: string; label: string; job: string; action: string };

const locale = ref(document.documentElement.lang);
const t = (key: string) => translate(locale.value, key);
function setLocale(event: Event) {
  locale.value = (event.target as HTMLSelectElement).value;
  document.documentElement.lang = locale.value;
}

const config = ref<Config>({ printers: [], selected: '' });
const selected = computed(() => config.value.printers.find(p => p.id === config.value.selected));
const snapshot = ref<Status>();
const jpeg = ref('');
const capturedAt = ref<Date>();
const busy = ref(false);
const refreshError = ref('');
const displayError = ref('');
const notice = ref('');
const detail = ref<'dashboard' | 'settings' | 'form'>('dashboard');
const ticket = ref<Ticket>();
const confirmDialog = ref<HTMLDialogElement>();
const removeDialog = ref<HTMLDialogElement>();
const firstConfirmAction = ref<HTMLButtonElement>();
const firstRemoveAction = ref<HTMLButtonElement>();
const defaultForm = () => ({ device: '', label: '', host: '', protocol: 'native', port: '', camera_port: '', api_key: '', clear_key: false });
const form = ref(defaultForm());
const formatter = computed(() => new Intl.NumberFormat(locale.value, { maximumFractionDigits: 1 }));
const fmt = (number: number) => formatter.value.format(number);
const formatTime = (time: Date) => time.toLocaleTimeString(locale.value, { hour: 'numeric', minute: '2-digit' });
const locked = computed(() => busy.value || !!ticket.value);
const confirmationWindow = 20_000;
let deadline = 0;
let expiry: ReturnType<typeof setTimeout> | undefined;
let commandButton: HTMLElement | null = null;

async function execute(callback: () => Promise<void>, refresh = false) {
  if (busy.value) return false;
  busy.value = true;
  if (!refresh) {
    displayError.value = '';
    notice.value = '';
  }
  try {
    await callback();
    return true;
  }
  catch (error) {
    const code = error instanceof Error ? error.message : 'unexpected';
    if (refresh) {
      refreshError.value = code;
      clearTelemetry();
    }
    else displayError.value = code;
    return false;
  } finally { busy.value = false; }
}

function clearTelemetry() {
  snapshot.value = undefined;
  clearCamera();
}

function clearCamera() {
  jpeg.value = '';
  capturedAt.value = undefined;
}

async function load(retry = false) {
  if (retry && !locked.value) {
    displayError.value = '';
    notice.value = '';
    clearCamera();
  }
  await execute(async () => {
    if (!selected.value || retry) {
      const current = await request<Config>('config');
      if (current.selected !== config.value.selected) clearTelemetry();
      config.value = current;
    }
    refreshError.value = '';
    if (!selected.value) return;
    const current = await request<Status>('status', { device: selected.value.id, retry });
    const previous = snapshot.value;
    if (current.job !== previous?.job || current.state !== previous?.state
        || (current.progress != null && previous?.progress != null && current.progress < previous.progress)) clearCamera();
    snapshot.value = current;
  }, true);
}

async function change(type: string, args: Record<string, unknown>, next: typeof detail.value = 'dashboard') {
  const changed = await execute(async () => {
    config.value = await request<Config>(type, args);
    clearTelemetry();
    refreshError.value = '';
    detail.value = next;
    form.value = defaultForm();
  });
  if (changed && next === 'dashboard') await load();
}

function selectPrinter(event: Event) {
  const field = event.target as HTMLSelectElement;
  const device = field.value;
  // The host is the source of truth. Keep showing the saved value while it answers.
  field.value = config.value.selected;
  if (!locked.value && device !== config.value.selected) void change('select', { device });
}

function toggleControls(event: Event) {
  if (!selected.value) return;
  const field = event.target as HTMLInputElement;
  const enabled = field.checked;
  field.checked = selected.value.enabled;
  if (!locked.value) void change('controls', { device: selected.value.id, enabled }, 'settings');
}

function saveForm() {
  if (locked.value) return;
  const values = { ...form.value };
  form.value.api_key = '';
  void change('save', values);
}

function openForm(printer?: Printer) {
  if (locked.value) return;
  detail.value = 'form';
  displayError.value = '';
  form.value = printer ? { ...defaultForm(), device: printer.id, label: printer.label, protocol: printer.protocol,
    port: String(printer.port), camera_port: printer.camera_port ? String(printer.camera_port) : '' } : defaultForm();
}

function openSettings() {
  if (locked.value) return;
  displayError.value = '';
  notice.value = '';
  form.value = defaultForm();
  detail.value = detail.value === 'dashboard' ? 'settings' : 'dashboard';
  clearTelemetry();
  if (detail.value === 'dashboard') void load();
}

async function prepare(action: string, event: Event) {
  if (locked.value || detail.value !== 'dashboard' || !selected.value?.enabled || !snapshot.value?.actions?.includes(action)) return;
  commandButton = event.currentTarget as HTMLElement;
  deadline = performance.now() + confirmationWindow;
  const prepared = await execute(async () => {
    ticket.value = await request<Ticket>('prepare', { device: selected.value?.id, action, retry: true });
    confirmDialog.value?.showModal();
    firstConfirmAction.value?.focus();
  });
  if (prepared && ticket.value) {
    expiry = setTimeout(() => void closeConfirm(true), Math.max(0, deadline - performance.now()));
  } else {
    clearTelemetry();
    await load();
  }
}

function clearTicket() {
  clearTimeout(expiry);
  confirmDialog.value?.close();
  ticket.value = undefined;
}

async function closeConfirm(expired = false) {
  if (!ticket.value) return;
  const opener = commandButton;
  commandButton = null;
  clearTicket();
  await execute(async () => {
    try { await request('dismiss'); }
    catch (error) {
      if (!(error instanceof Error) || error.message !== 'unknown_request') throw error;
    }
  });
  if (expired) displayError.value = 'confirmation';
  await nextTick();
  opener?.focus();
}

async function send() {
  if (busy.value || detail.value !== 'dashboard') return;
  if (performance.now() >= deadline) {
    await closeConfirm(true);
    return;
  }
  const token = ticket.value?.token;
  if (!token) return;
  commandButton = null;
  clearTicket();
  clearTelemetry();
  await execute(async () => {
    await request('run', { device: selected.value?.id, token });
    notice.value = 'commandSent';
  });
  await load();
}

async function capture() {
  if (locked.value || detail.value !== 'dashboard' || !snapshot.value || !selected.value?.camera_port) return;
  await execute(async () => {
    clearCamera();
    const result = await request<{ jpeg: string }>('camera', { device: selected.value?.id, retry: true });
    jpeg.value = 'data:image/jpeg;base64,' + result.jpeg;
    capturedAt.value = new Date();
  });
}

async function remove() {
  if (locked.value || detail.value !== 'settings') return;
  removeDialog.value?.close();
  await change('remove', { device: selected.value?.id }, 'settings');
}

function openRemove() {
  if (locked.value) return;
  removeDialog.value?.showModal();
  firstRemoveAction.value?.focus();
}

const connection = computed(() => snapshot.value ? 'online' : refreshError.value ? 'disconnected' : busy.value && selected.value ? 'connecting' : 'disconnected');
let timer: ReturnType<typeof setInterval>;
onMounted(() => {
  void load();
  timer = setInterval(() => {
    if (!document.hidden && selected.value && detail.value === 'dashboard' && !locked.value && !refreshError.value) void load();
  }, 5000);
});
onUnmounted(() => {
  clearInterval(timer);
  clearTimeout(expiry);
});
</script>

<template>
  <main>
    <header>
      <div class="brand">
        <img class="mark" :src="mark" alt="" width="40" height="40">
        <h1>Creality Control</h1>
      </div>
      <button type="button" class="quiet" :disabled="locked" @click="openSettings">
        {{ t(detail === 'dashboard' ? 'settings' : 'dashboard') }}
      </button>
    </header>
    <p v-if="displayError" class="notice error" role="alert">{{ t(displayError) }}</p>
    <p v-if="notice" class="notice" role="status">{{ t(notice) }}</p>

    <template v-if="detail === 'dashboard'">
      <section v-if="!selected" class="panel empty">
        <p v-if="refreshError" class="notice error" role="alert">{{ t(refreshError) }}</p>
        <p v-else-if="busy" role="status">{{ t('loadingPrinters') }}</p>
        <template v-else>
          <h2>{{ t('emptyTitle') }}</h2>
          <p>{{ t('emptyBody') }}</p>
        </template>
        <button v-if="refreshError" :disabled="busy" class="quiet" @click="load(true)">{{ t('refresh') }}</button>
        <button v-else-if="!busy" class="primary" @click="openForm()">{{ t('add') }}</button>
      </section>
      <template v-else>
        <div class="toolbar">
          <div class="printer"><label for="printer">{{ t('printer') }}</label>
            <select id="printer" :value="config.selected" :disabled="locked" @change="selectPrinter">
              <option v-for="printer in config.printers" :key="printer.id" :value="printer.id">{{ printer.label }}</option>
            </select>
          </div>
          <p class="connection"><span :class="{ connected: snapshot }"></span>{{ t(connection) }} · {{ t(selected.protocol) }}</p>
          <button class="quiet" :disabled="locked" @click="load(true)">{{ t('refresh') }}</button>
        </div>
        <p v-if="refreshError" class="notice error" role="alert">{{ t(refreshError) }}</p>

        <section class="panel job">
          <div class="heading">
            <h2>{{ t('currentJob') }}</h2>
            <span v-if="snapshot" class="state">{{ t(snapshot.state) }}</span>
          </div>
          <p class="file">{{ snapshot?.job || (snapshot ? t('noJob') : '—') }}</p>
          <div v-if="snapshot?.progress != null" class="progress">
            <progress :value="snapshot.progress" max="100" :aria-label="t('currentJob')"></progress><span>{{ fmt(snapshot.progress) }}%</span>
          </div>
          <p v-if="snapshot?.error_code" class="notice error">{{ t('firmwareError') }} {{ snapshot.error_code }}</p>
          <div v-if="snapshot?.actions?.length" class="actions">
            <button v-for="action in snapshot.actions" :key="action" :disabled="locked" class="quiet"
                :class="{ destructive: action === 'cancel' }" @click="prepare(action, $event)">{{ t(action) }}</button>
          </div>
        </section>

        <div class="grid">
          <section class="panel">
            <h2>{{ t('temperatures') }}</h2>
            <dl class="temps">
              <div v-for="(temp, sensor) in snapshot?.temps || { nozzle: [null, null], bed: [null, null] }" :key="sensor">
                <dt>{{ t(sensor) }}</dt>
                <dd>{{ temp[0] == null ? '—' : fmt(temp[0]) + ' °C' }}
                  <small v-if="temp[1] != null">/ {{ fmt(temp[1]) }} °C</small>
                </dd>
              </div>
            </dl>
          </section>
          <section class="panel">
            <div class="heading"><h2>{{ t('camera') }}</h2></div>
            <figure v-if="jpeg && capturedAt">
              <img :src="jpeg" :alt="t('camera')">
              <figcaption class="hint">{{ t('capturedAt') }} <time :datetime="capturedAt.toISOString()">{{ formatTime(capturedAt) }}</time></figcaption>
            </figure>
            <p v-else class="hint">{{ t(selected.camera_port ? 'cameraEmpty' : 'cameraHelp') }}</p>
            <button v-if="selected.camera_port" :disabled="locked || !snapshot" class="quiet" @click="capture">{{ t('capture') }}</button>
          </section>
        </div>

        <section v-if="snapshot?.boxes.length" class="panel">
          <h2>{{ t('cfs') }}</h2>
          <section v-for="box in snapshot.boxes" :key="box.id" class="cfs">
            <div class="heading">
              <h3>{{ t('module') }} {{ box.id + 1 }}</h3>
              <p class="hint" v-if="box.temperature != null || box.humidity != null">
                <span v-if="box.temperature != null">{{ fmt(box.temperature) }} °C</span>
                <span v-if="box.temperature != null && box.humidity != null"> · </span>
                <span v-if="box.humidity != null">{{ t('humidity') }} {{ fmt(box.humidity) }}%</span>
              </p>
            </div>
            <ul class="slots">
              <li v-for="slot in box.slots" :key="slot.id">
                <div class="slot-title"><i v-if="slot.color" :style="{ backgroundColor: slot.color }"></i>{{ t('slot') }} {{ slot.id + 1 }}</div>
                <strong>{{ slot.type || slot.name || t('unread') }}</strong>
                <small v-if="slot.percent != null">{{ fmt(slot.percent) }}%</small>
              </li>
            </ul>
          </section>
        </section>
      </template>
    </template>
    <template v-else-if="detail === 'settings'">
      <section class="panel">
        <div class="heading"><h2>{{ t('printers') }}</h2><button class="primary" :disabled="busy" @click="openForm()">{{ t('add') }}</button></div>
        <ul class="saved">
          <li v-for="printer in config.printers" :key="printer.id">
            <div><strong>{{ printer.label }}</strong><small>{{ t(printer.protocol) }}</small></div>
            <button :disabled="busy" class="quiet" @click="openForm(printer)">{{ t('edit') }}</button>
          </li>
        </ul>
        <template v-if="selected">
          <label class="check"><input type="checkbox" :checked="selected.enabled" :disabled="busy"
            @change="toggleControls">
            {{ t('controls') }} · {{ selected.label }}
          </label>
          <p class="hint">{{ t('controlHelp') }}</p>
          <button class="quiet destructive" :disabled="busy" @click="openRemove">{{ t('remove') }} · {{ selected.label }}</button>
        </template>
      </section>
      <section class="panel">
        <label for="language">{{ t('language') }}</label>
        <select id="language" :value="locale" :disabled="busy" @change="setLocale"><option value="en">English</option><option value="pt-BR">Português (Brasil)</option></select>
      </section>
    </template>
    <form v-else class="panel form" @submit.prevent="saveForm">
      <h2>{{ t(form.device ? 'edit' : 'add') }}</h2>
      <fieldset :disabled="busy">
        <label>{{ t('label') }}<input v-model.trim="form.label" required maxlength="60" autocomplete="off"></label>
        <label>{{ t('address') }}<input v-model.trim="form.host" :required="!form.device" inputmode="decimal" maxlength="15" autocomplete="off" spellcheck="false">
          <small v-if="form.device">{{ t('addressKeep') }}</small>
        </label>
        <label>{{ t('protocol') }}
          <select v-model="form.protocol" @change="form.port = ''; form.camera_port = ''; form.api_key = ''; form.clear_key = false">
            <option value="native">{{ t('native') }}</option><option value="moonraker">{{ t('moonraker') }}</option>
          </select>
        </label>
        <div class="grid">
          <label>{{ t('port') }}<input v-model="form.port" inputmode="numeric" pattern="[0-9]{1,5}" :placeholder="form.protocol === 'native' ? '9999' : '7125'"></label>
          <label>{{ t('cameraPort') }}<input v-model="form.camera_port" inputmode="numeric" pattern="[0-9]{1,5}" :placeholder="form.protocol === 'native' ? '8080' : '80'"></label>
        </div>
        <template v-if="form.protocol === 'moonraker'">
          <label>{{ t('apiKey') }}<input v-model="form.api_key" :disabled="form.clear_key" maxlength="256" type="password" autocomplete="new-password"></label>
          <label v-if="config.printers.find(p => p.id === form.device)?.has_key" class="check">
            <input v-model="form.clear_key" type="checkbox" @change="form.api_key = ''">{{ t('clearKey') }}
          </label>
        </template>
        <div class="actions">
          <button type="button" class="quiet" :disabled="busy" @click="detail = 'settings'; form = defaultForm(); displayError = ''">{{ t('back') }}</button>
          <button class="primary" :disabled="busy">{{ t('save') }}</button>
        </div>
      </fieldset>
    </form>

    <dialog ref="confirmDialog" aria-labelledby="confirm-title" aria-describedby="confirm-target confirm-help" @cancel.prevent="closeConfirm()">
      <h2 id="confirm-title">{{ t('confirmTitle') }}</h2>
      <template v-if="ticket">
        <p><strong>{{ t(ticket.action) }}</strong></p><p id="confirm-target">{{ ticket.label }} · {{ ticket.job }}</p>
        <p id="confirm-help" class="hint">{{ t('confirmText') }}</p>
      </template>
      <div class="actions">
        <button ref="firstConfirmAction" type="button" class="quiet" autofocus @click="closeConfirm()">{{ t('close') }}</button>
        <button type="button" :disabled="busy || !ticket" :class="ticket?.action === 'cancel' ? 'quiet destructive' : 'primary'" @click="send">{{ t('confirm') }}</button>
      </div>
    </dialog>
    <dialog ref="removeDialog" aria-labelledby="remove-title" aria-describedby="remove-target remove-help">
      <h2 id="remove-title">{{ t('removeTitle') }}</h2><p id="remove-target"><strong>{{ selected?.label }}</strong></p><p id="remove-help" class="hint">{{ t('removeMessage') }}</p>
      <div class="actions">
        <button ref="firstRemoveAction" type="button" class="quiet" autofocus @click="removeDialog?.close()">{{ t('close') }}</button>
        <button type="button" class="quiet destructive" @click="remove">{{ t('remove') }}</button>
      </div>
    </dialog>
  </main>
</template>

<style scoped>
main { max-width: 972px; margin: auto; padding: clamp(12px, 3vw, 28px); display: grid; gap: 14px; }
header, .toolbar, .heading, .brand, .actions, .saved li, .check, .slot-title { display: flex; align-items: center; gap: 10px; }
header, .heading, .saved li { justify-content: space-between; }
header { border-bottom: 1px solid var(--oui-border); padding-bottom: 14px; }
header h1, h2, h3, p { margin: 0; }
header h1 { font-size: 1.25rem; font-weight: 700; letter-spacing: -.025em; line-height: 1.15; }
h2 { font-size: 1rem; line-height: 1.3; font-weight: 700; }
h3 { font-weight: 700; font-size: .87rem; }
.mark { display: block; width: 40px; height: 40px; flex: 0 0 40px; }
button, input:not([type=checkbox]), select { border: 1px solid var(--oui-control-border); border-radius: 7px; min-height: 36px; font: inherit; max-width: 100%; }
button { padding: 6px 11px; font-weight: 700; cursor: pointer; line-height: 1.2; }
button:disabled { opacity: .55; cursor: wait; }
button:focus-visible, input:focus-visible, select:focus-visible { outline: 2px solid var(--oui-primary); outline-offset: 2px; }
.quiet, input:not([type=checkbox]), select { background: var(--oui-control); color: var(--oui-text); }
button.quiet:hover:not(:disabled) { background: var(--oui-control-hover); }
button.primary { color: var(--oui-on-primary); background: var(--oui-primary); border-color: var(--oui-primary); }
button.primary:hover:not(:disabled) { background: var(--oui-primary-hover); }
button.destructive { color: var(--oui-danger); }
input:not([type=checkbox]), select { padding: 5px 8px; }
.toolbar { flex-wrap: wrap; }
.printer { display: grid; gap: 4px; flex: 1; min-width: min(100%, 180px); max-width: 350px; }
label, dt { font-size: .84rem; font-weight: 700; }
.connection { color: var(--oui-muted); font-size: .8rem; flex: 1; min-width: max-content; }
.connection span { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--oui-muted); margin-right: 6px; }
.connection span.connected { background: var(--oui-success); }
.panel, dialog { border: 1px solid var(--oui-border); border-radius: 12px; color: var(--oui-text); background: var(--oui-surface); padding: 16px; min-width: 0; }
.panel { display: grid; gap: 12px; align-content: start; }
.panel > button { justify-self: start; }
.empty { text-align: center; justify-items: center; padding: clamp(24px, 7vw, 60px) 16px; }
.empty > button { justify-self: center; }
.empty p, .hint, small { color: var(--oui-muted); font-size: .84rem; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 275px), 1fr)); gap: 14px; }
.form { max-width: 620px; }
.form fieldset { display: grid; gap: 12px; min-width: 0; padding: 0; margin: 0; border: 0; }
.form label:not(.check) { display: grid; gap: 5px; min-width: 0; }
.state { color: var(--oui-primary-text); background: var(--oui-primary-soft); border-radius: 18px; font-size: .78rem; font-weight: 700; padding: 3px 9px; }
.file { font-size: clamp(1rem, 3vw, 1.38rem); font-weight: 700; overflow-wrap: anywhere; }
.progress { display: flex; align-items: center; gap: 12px; font-weight: 700; font-variant-numeric: tabular-nums; }
progress { flex: 1; min-width: 0; height: 8px; accent-color: var(--oui-primary); border: 0; border-radius: 5px; background: var(--oui-inset); }
progress::-webkit-progress-bar { background: var(--oui-inset); border-radius: 5px; }
progress::-webkit-progress-value { background: var(--oui-primary); border-radius: 5px; }
.temps { margin: 0; display: grid; gap: 10px; }
.temps > div { display: flex; gap: 9px; justify-content: space-between; align-items: baseline; }
.temps dd { margin: 0; font-weight: 700; font-variant-numeric: tabular-nums; }
.slots, .saved { list-style: none; padding: 0; margin: 0; }
.slots { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 110px), 1fr)); gap: 8px; margin-top: 8px; }
.slots li { background: var(--oui-inset); border-radius: 8px; padding: 8px; overflow-wrap: anywhere; }
.slots small, .saved small { display: block; }
.slot-title { font-size: .78rem; color: var(--oui-muted); }
.slot-title i { width: 12px; height: 12px; border: 1px solid var(--oui-border); border-radius: 50%; }
.saved li { border-bottom: 1px solid var(--oui-border); padding: 8px 0; overflow-wrap: anywhere; }
.actions { flex-wrap: wrap; }
.notice { padding: 9px 12px; border-radius: 8px; background: var(--oui-info-bg); color: var(--oui-text); }
.notice.error { background: var(--oui-danger-bg); color: var(--oui-danger); }
figure { margin: 0; }
figure img { width: 100%; max-height: 280px; object-fit: contain; border-radius: 8px; background: var(--oui-inset); }
figcaption { margin-top: 6px; }
dialog { margin: auto; max-width: min(420px, calc(100% - 24px)); }
dialog p { margin-top: 10px; overflow-wrap: anywhere; }
dialog .actions { justify-content: flex-end; margin-top: 16px; }
dialog::backdrop { background: rgb(0 0 0 / .58); }
</style>
