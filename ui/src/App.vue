<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import mark from '../../assets/orca-cloud/crealitycontrol-tile.svg?inline';
import { request, requestConfig, type Config, type Printer } from './bridge';
import { useLiveCamera } from './liveCamera';
import { translate } from './strings';
import TemperatureTrend from './TemperatureTrend.vue';

type Slot = { id: number; state?: number | null; type: string; name: string; color: string; percent: number | null;
  profile?: { status: string; name: string; material?: string };
  spool?: { id: number; name: string; grams: number | null }; spool_state?: string };
type Status = { state: string; job: string; progress: number | null; temps: Record<string, [number | null, number | null]>;
  boxes: { id: number; connected?: boolean; temperature: number | null; humidity: number | null; slots: Slot[] }[];
  external?: Slot | null; error_code: string; actions?: string[];
  spooler?: { state: string; age?: number; unplaced?: number };
  timing?: { elapsed_seconds: number | null; remaining_seconds: number | null; current_layer: number | null; total_layers: number | null };
  diagnostics?: { state_message: string; job_message: string; error_code: string } };
type PrinterInfo = { model: string; hostname: string; firmware_version: string; state: string; state_message: string };
type PrinterFile = { path: string; size_bytes: number | null; modified_at: number | null };
type HistoryJob = { name: string; state: string; started_at: number | null; duration_seconds: number | null };
type History = { jobs: HistoryJob[]; truncated: boolean };
type PrinterFiles = { files: PrinterFile[]; truncated: boolean };
type Metadata = PrinterFile & { estimated_seconds: number | null; total_layers: number | null; filament_mm: number | null; slicer: string };
type Project = { status: string; slots: { slot: number; material: string; color: string }[] };
type Ticket = { token: string; label: string; job: string; action: string };

const locale = ref(document.documentElement.lang);
const t = (key: string) => translate(locale.value, key);
function setLocale(event: Event) {
  locale.value = (event.target as HTMLSelectElement).value;
  document.documentElement.lang = locale.value;
}

const config = ref<Config>({ revision: '', printers: [], selected: '' });
const selected = computed(() => config.value.printers.find(p => p.id === config.value.selected));
const snapshot = ref<Status>();
const sampledAt = ref(0);
const sampleAge = ref(0);
const sampleLifetime = 30_000;
let visibilityEpoch = 0;
const syncStatus = ref('');
const finish = computed(() => {
  const seconds = snapshot.value?.timing?.remaining_seconds;
  if (snapshot.value?.state !== 'printing' || !seconds || !sampledAt.value) return;
  const date = new Date(sampledAt.value + seconds * 1000);
  const today = date.toDateString() === new Date(sampledAt.value).toDateString();
  const text = date.toLocaleString(locale.value, { hour: 'numeric', minute: '2-digit',
    ...(!today && { day: 'numeric', month: 'short' }) });
  return { iso: date.toISOString(), text };
});
const jpeg = ref('');
const capturedAt = ref<Date>();
const autoCamera = ref(false);
const zoomed = ref(false);
const viewfinder = ref<HTMLDivElement>();
const zoomButton = ref<HTMLButtonElement>();
const { video, active: live, playing, error: liveError, start: startLive, stop: stopLive } = useLiveCamera();
let cameraEpoch = 0;
let staleTimer: ReturnType<typeof setTimeout>;
const printerInfo = ref<PrinterInfo>();
const printerFiles = ref<PrinterFiles>();
const fileFilter = ref('');
const metadata = ref<Metadata>();
const printHistory = ref<History>();
const historyFilter = ref('');
const historyLoading = ref(false);
const historyError = ref('');
let historyEpoch = 0;
const project = ref<Project>();
const busy = ref(false);
const refreshError = ref('');
const displayError = ref('');
const errorContext = ref('');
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
const unit = (value: number, name: Intl.NumberFormatOptions['unit']) =>
  new Intl.NumberFormat(locale.value, { style: 'unit', unit: name, unitDisplay: 'short', maximumFractionDigits: 1 }).format(value);
function duration(seconds: number) {
  const rounded = Math.round(seconds);
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor(rounded / 60) % 60;
  if (hours) return unit(hours, 'hour') + ' ' + unit(minutes, 'minute');
  if (minutes) return unit(minutes, 'minute') + ' ' + unit(rounded % 60, 'second');
  return unit(rounded, 'second');
}
const fileSize = (bytes: number) => bytes >= 1e6 ? unit(bytes / 1e6, 'megabyte')
  : bytes >= 1000 ? unit(bytes / 1000, 'kilobyte') : unit(bytes, 'byte');
const filteredFiles = computed(() => {
  const query = fileFilter.value.trim().toLocaleLowerCase(locale.value);
  return printerFiles.value?.files.filter(file => file.path.toLocaleLowerCase(locale.value).includes(query)) ?? [];
});
const filteredHistory = computed(() => {
  const query = historyFilter.value.trim().toLocaleLowerCase(locale.value);
  return printHistory.value?.jobs.filter(job => job.name.toLocaleLowerCase(locale.value).includes(query)) ?? [];
});
const spooler = computed(() => snapshot.value?.spooler?.state && snapshot.value.spooler.state !== 'absent'
  ? snapshot.value.spooler : undefined);
const spoolerHelp = computed(() => t('spoolerHelp').replaceAll('{name}', selected.value?.label ?? ''));
const firmwareError = computed(() => snapshot.value?.diagnostics?.error_code || snapshot.value?.error_code);
const reviewRequired = ref(false);
const locked = computed(() => reviewRequired.value || busy.value || !!ticket.value);
const confirmationWindow = 20_000;
let deadline = 0;
let expiry: ReturnType<typeof setTimeout> | undefined;
let commandButton: HTMLElement | null = null;

async function execute(callback: () => Promise<void>, refresh = false, context = '') {
  if (busy.value) return false;
  busy.value = true;
  if (!refresh) {
    errorContext.value = '';
    displayError.value = '';
    notice.value = '';
  }
  try {
    await callback();
    return true;
  }
  catch (error) {
    const code = error instanceof Error ? error.message : 'unexpected';
    stopCamera();
    if (code === 'config_changed' || code === 'config_unknown') {
      clearTelemetry();
      clearDetails();
      clearHistory();
      form.value = defaultForm();
      reviewRequired.value = true;
      detail.value = 'settings';
      errorContext.value = '';
      displayError.value = code;
      refreshError.value = '';
      try { config.value = await requestConfig(); }
      catch (failure) {
        config.value = { revision: '', printers: [], selected: '' };
        detail.value = 'dashboard';
        refreshError.value = failure instanceof Error ? failure.message : 'unexpected';
      }
    } else if (refresh) {
      refreshError.value = code;
      clearTelemetry();
      clearDetails();
    }
    else {
      errorContext.value = context;
      displayError.value = code;
    }
    return false;
  } finally { busy.value = false; }
}

function clearTelemetry() {
  clearTimeout(staleTimer);
  sampledAt.value = 0;
  snapshot.value = undefined;
  stopCamera();
}

function updateAge() {
  if (!sampledAt.value) return;
  const elapsed = Date.now() - sampledAt.value;
  sampleAge.value = Math.max(0, Math.floor(elapsed / 1000));
  if (snapshot.value && (elapsed < 0 || elapsed >= sampleLifetime)) {
    snapshot.value = undefined;
    syncStatus.value = '';
    stopCamera();
    void closeConfirm(true);
  }
}

function clearCamera() {
  cameraEpoch += 1;
  jpeg.value = '';
  capturedAt.value = undefined;
  zoomed.value = false;
}

function stopCamera() {
  autoCamera.value = false;
  stopLive();
  clearCamera();
}

async function toggleZoom() {
  zoomed.value = !zoomed.value;
  await nextTick();
  (zoomed.value ? viewfinder : zoomButton).value?.focus();
}

function toggleLive() {
  if (live.value) return stopCamera();
  if (locked.value || !snapshot.value || selected.value?.protocol !== 'native' || document.hidden) return;
  stopCamera();
  displayError.value = '';
  void startLive(selected.value.id);
}

async function checkSync() {
  if (locked.value || !selected.value) return;
  const device = selected.value.id;
  syncStatus.value = '';
  await execute(async () => { syncStatus.value = await request<string>('sync_status', { device }); });
}

function clearDetails() {
  syncStatus.value = '';
  printerInfo.value = undefined;
  printerFiles.value = undefined;
  fileFilter.value = '';
  metadata.value = undefined;
  project.value = undefined;
}

function clearHistory() {
  historyEpoch += 1;
  printHistory.value = undefined;
  historyFilter.value = '';
  historyLoading.value = false;
  historyError.value = '';
}

function visibilityChanged() {
  if (document.hidden) {
    visibilityEpoch++;
    clearTelemetry();
    syncStatus.value = '';
    void closeConfirm();
  } else if (selected.value && detail.value === 'dashboard' && !locked.value && !refreshError.value) {
    void load();
  }
}

async function load(retry = false) {
  if (retry && !locked.value) {
    displayError.value = '';
    notice.value = '';
    syncStatus.value = '';
    stopCamera();
  }
  await execute(async () => {
    if (!selected.value || retry) {
      const current = await requestConfig().catch(error => {
        if (error.message === 'unexpected') {
          reviewRequired.value = true;
          config.value = { revision: '', printers: [], selected: '' };
          clearHistory();
        }
        throw error;
      });
      if (current.revision !== config.value.revision) {
        clearHistory();
        clearTelemetry();
        clearDetails();
      }
      config.value = current;
      if (reviewRequired.value) {
        refreshError.value = '';
        detail.value = 'settings';
        return;
      }
    }
    refreshError.value = '';
    if (!selected.value) return;
    if (document.hidden) return;
    const epoch = visibilityEpoch;
    const current = await request<Status>('status', { device: selected.value.id, retry });
    if (document.hidden || epoch !== visibilityEpoch) return;
    const previous = snapshot.value;
    const elapsed = current.timing?.elapsed_seconds;
    const lastElapsed = previous?.timing?.elapsed_seconds;
    if (current.job !== previous?.job || current.state !== previous?.state
        || (elapsed != null && lastElapsed != null && elapsed < lastElapsed)
        || (current.progress != null && previous?.progress != null && current.progress < previous.progress)) stopCamera();
    snapshot.value = current;
    clearTimeout(staleTimer);
    sampledAt.value = Date.now();
    sampleAge.value = 0;
    staleTimer = setTimeout(updateAge, sampleLifetime);
    if (autoCamera.value && !document.hidden && detail.value === 'dashboard') {
      try { await readCamera(selected.value.id, false); }
      catch (error) {
        stopCamera();
        errorContext.value = 'cameraTitle';
        displayError.value = error instanceof Error ? error.message : 'unexpected';
      }
    }
  }, true);
}

async function change(type: string, args: Record<string, unknown>, next: typeof detail.value = 'dashboard') {
  if (locked.value) return;
  stopCamera();
  clearHistory();
  const changed = await execute(async () => {
    try {
      config.value = await requestConfig(type, { ...args, revision: config.value.revision });
    } catch (error) {
      if (error instanceof Error && ['timeout', 'no_host', 'unexpected'].includes(error.message)) {
        throw new Error('config_unknown');
      }
      throw error;
    }
    clearTelemetry();
    clearDetails();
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

function toggleSend(event: Event) {
  const printer = selected.value;
  if (!printer || printer.protocol !== 'moonraker') return;
  const field = event.target as HTMLInputElement;
  const enabled = field.checked;
  field.checked = printer.send_enabled === true;
  if (!locked.value) void change('send_settings', { device: printer.id, enabled }, 'settings');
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

function confirmReview(event: MouseEvent) {
  if (busy.value || event.detail > 1) return;
  reviewRequired.value = false;
  displayError.value = '';
}

function openSettings() {
  if (locked.value || !config.value.revision) return;
  displayError.value = '';
  notice.value = '';
  form.value = defaultForm();
  detail.value = detail.value === 'dashboard' ? 'settings' : 'dashboard';
  clearHistory();
  clearTelemetry();
  clearDetails();
  if (detail.value === 'dashboard') void load();
}

async function prepare(action: string, event: Event) {
  updateAge();
  if (document.hidden || locked.value || detail.value !== 'dashboard' || !selected.value?.enabled || !snapshot.value?.actions?.includes(action)) return;
  stopCamera();
  const epoch = visibilityEpoch;
  commandButton = event.currentTarget as HTMLElement;
  deadline = performance.now() + confirmationWindow;
  const prepared = await execute(async () => {
    const result = await request<Ticket>('prepare', { device: selected.value?.id, action, retry: true });
    updateAge();
    if (document.hidden || epoch !== visibilityEpoch || !snapshot.value || performance.now() >= deadline) {
      await dismiss();
      return;
    }
    ticket.value = result;
    await nextTick();
    if (!ticket.value || document.hidden || epoch !== visibilityEpoch) {
      clearTicket();
      await dismiss();
      return;
    }
    confirmDialog.value?.showModal();
    firstConfirmAction.value?.focus();
  });
  if (prepared && ticket.value) {
    expiry = setTimeout(() => void closeConfirm(true), Math.max(0, deadline - performance.now()));
  } else {
    commandButton = null;
    clearTelemetry();
    if (!document.hidden) await load();
  }
}

async function dismiss() {
  try { await request('dismiss'); }
  catch (error) {
    if (!(error instanceof Error) || error.message !== 'unknown_request') throw error;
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
  await execute(dismiss);
  if (expired) displayError.value = 'confirmation';
  await nextTick();
  opener?.focus();
}

async function send() {
  if (busy.value || detail.value !== 'dashboard') return;
  updateAge();
  if (document.hidden || !snapshot.value || performance.now() >= deadline) {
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

async function readCamera(device: string, retry: boolean) {
  const epoch = cameraEpoch;
  const result = await request<{ jpeg: string }>('camera', { device, retry });
  if (epoch !== cameraEpoch || document.hidden || detail.value !== 'dashboard' || selected.value?.id !== device) return;
  jpeg.value = 'data:image/jpeg;base64,' + result.jpeg;
  capturedAt.value = new Date();
}

async function capture() {
  const printer = selected.value;
  if (live.value || locked.value || detail.value !== 'dashboard' || !snapshot.value || !printer?.camera_port || document.hidden) return;
  await execute(async () => {
    stopLive();
    clearCamera();
    await readCamera(printer.id, true);
  }, false, 'cameraTitle');
}

function toggleCamera(event: Event) {
  if (!(event.target as HTMLInputElement).checked) stopCamera();
  else if (!live.value && !locked.value && snapshot.value && selected.value?.camera_port && !document.hidden) autoCamera.value = true;
}

async function readInfo() {
  if (locked.value || !selected.value || !snapshot.value) return;
  const device = selected.value.id;
  await execute(async () => {
    printerInfo.value = undefined;
    printerInfo.value = await request<PrinterInfo>('info', { device, retry: true });
  }, false, 'printerInfo');
}

async function readFiles() {
  if (locked.value || !selected.value || !snapshot.value) return;
  const device = selected.value.id;
  await execute(async () => {
    printerFiles.value = undefined;
    metadata.value = undefined;
    printerFiles.value = await request<PrinterFiles>('files', { device, retry: true });
  }, false, 'files');
}

async function readHistory() {
  const device = selected.value?.id;
  if (!device || locked.value || !snapshot.value || historyLoading.value) return;
  const epoch = ++historyEpoch;
  historyLoading.value = true;
  historyError.value = '';
  try {
    const result = await request<History>('history', { device, retry: true });
    if (epoch === historyEpoch) printHistory.value = result;
  } catch (error) {
    if (epoch === historyEpoch) {
      printHistory.value = undefined;
      historyError.value = error instanceof Error ? error.message : 'unexpected';
    }
  } finally {
    if (epoch === historyEpoch) historyLoading.value = false;
  }
}

async function readMetadata(path: string) {
  const printer = selected.value;
  if (locked.value || !snapshot.value || printer?.protocol !== 'moonraker'
      || !printerFiles.value?.files.some(file => file.path === path)) return;
  await execute(async () => {
    metadata.value = undefined;
    metadata.value = await request<Metadata>('metadata', { device: printer.id, path, retry: true });
  }, false, 'metadata');
}

function filamentMatch(slot: Project['slots'][number]) {
  const material = slot.material.trim().toUpperCase();
  const boxes = snapshot.value?.boxes.filter(box => box.connected === true ||
    (box.connected == null && selected.value?.protocol === 'moonraker'));
  if (!sampledAt.value || !material || !slot.color || !boxes?.some(box => box.slots.length))
    return t('missingFilamentData');
  const matches = boxes.flatMap(box => box.slots
    .filter(s => (s.state === 1 || s.state === 2) && s.profile?.status === 'matched' &&
      s.profile.material?.toUpperCase() === material && s.color.toUpperCase() === slot.color.toUpperCase())
    .map(s => `${t('module')} ${box.id + 1} · ${t('slot')} ${s.id + 1}`));
  return matches.length ? t('sameFilament') + ' · ' + matches.join(', ') : t('noFilamentMatch');
}

async function readProject() {
  if (locked.value || !selected.value) return;
  const device = selected.value.id;
  await execute(async () => {
    project.value = undefined;
    project.value = await request<Project>('project', { device });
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

const connection = computed(() => {
  if (snapshot.value) return 'online';
  if (sampledAt.value) return 'stale';
  return !refreshError.value && busy.value && selected.value ? 'connecting' : 'disconnected';
});
let timer: ReturnType<typeof setInterval>;
let ageTimer: ReturnType<typeof setInterval>;
onMounted(() => {
  document.addEventListener('visibilitychange', visibilityChanged);
  void load();
  ageTimer = setInterval(updateAge, 1000);
  timer = setInterval(() => {
    if (!document.hidden && selected.value && detail.value === 'dashboard' && !locked.value && !refreshError.value) void load();
  }, 5000);
});
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', visibilityChanged);
  stopCamera();
  clearHistory();
  clearInterval(timer);
  clearInterval(ageTimer);
  clearTimeout(staleTimer);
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
      <button v-if="reviewRequired && config.revision" type="button" class="primary" :disabled="busy" @click="confirmReview">
        {{ t('reviewed') }}
      </button>
      <button v-else type="button" class="quiet" :disabled="locked || !config.revision" @click="openSettings">
        {{ t(detail === 'dashboard' ? 'settings' : 'dashboard') }}
      </button>
    </header>
    <p v-if="displayError" class="notice error" role="alert">{{ errorContext ? t(errorContext) + ' · ' : '' }}{{ t(displayError) }}</p>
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
          <p class="connection"><span :class="{ connected: snapshot }"></span>{{ t(connection) }} · {{ t(selected.protocol) }}
            <small v-if="sampledAt">{{ t('sampleAge') }} · {{ duration(sampleAge) }}</small>
          </p>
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
          <dl v-if="snapshot?.timing" class="facts timing">
            <div v-if="snapshot.timing.elapsed_seconds != null"><dt>{{ t('elapsed') }}</dt><dd>{{ duration(snapshot.timing.elapsed_seconds) }}</dd></div>
            <div v-if="snapshot.timing.remaining_seconds != null"><dt>{{ t('remaining') }}</dt><dd>{{ duration(snapshot.timing.remaining_seconds) }}</dd></div>
            <div v-if="finish"><dt>{{ t('finish') }}</dt><dd><time :datetime="finish.iso">{{ finish.text }}</time></dd></div>
            <div v-if="snapshot.timing.current_layer != null || snapshot.timing.total_layers != null">
              <dt>{{ t('layers') }}</dt>
              <dd>{{ snapshot.timing.current_layer == null ? '—' : fmt(snapshot.timing.current_layer) }} / {{ snapshot.timing.total_layers == null ? '—' : fmt(snapshot.timing.total_layers) }}</dd>
            </div>
          </dl>
          <p v-if="firmwareError" class="notice error">{{ t('firmwareError') }} {{ firmwareError }}</p>
          <p v-if="snapshot?.diagnostics?.state_message" class="hint wrapped">{{ snapshot.diagnostics.state_message }}</p>
          <p v-if="snapshot?.diagnostics?.job_message && snapshot.diagnostics.job_message !== snapshot.diagnostics.state_message" class="hint wrapped">{{ snapshot.diagnostics.job_message }}</p>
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
                <TemperatureTrend :value="temp[0]" :at="snapshot ? sampledAt : 0" :label="t(sensor) + ' · ' + t('trend')" />
                <dd>{{ temp[0] == null ? '—' : fmt(temp[0]) + ' °C' }}
                  <small v-if="temp[1] != null">/ {{ fmt(temp[1]) }} °C</small>
                </dd>
              </div>
            </dl>
          </section>
          <section class="panel">
            <div class="heading section-tools">
              <h2>{{ t('cameraTitle') }}</h2>
              <button v-if="playing || jpeg" ref="zoomButton" class="quiet" :aria-pressed="zoomed" @click="toggleZoom">{{ t('zoom') }}</button>
            </div>
            <figure v-show="jpeg || live">
              <div ref="viewfinder" class="viewfinder" :class="{ zoomed }" :tabindex="zoomed ? 0 : undefined" @keydown.esc="zoomed && toggleZoom()">
                <img v-if="jpeg" :src="jpeg" :alt="t('camera')">
                <video v-show="live" ref="video" :aria-label="t('liveView')" playsinline muted disablepictureinpicture></video>
              </div>
              <figcaption v-if="jpeg && capturedAt" class="hint">{{ t('capturedAt') }} <time :datetime="capturedAt.toISOString()">{{ formatTime(capturedAt) }}</time></figcaption>
              <figcaption v-if="live" role="status">{{ t(playing ? 'liveView' : 'liveConnecting') }}</figcaption>
            </figure>
            <template v-if="selected.protocol === 'native'">
              <p v-if="liveError" class="notice error" role="alert">{{ t(liveError) }}</p>
              <p v-if="!live" class="hint">{{ t('liveHelp') }}</p>
              <button :disabled="!live && (locked || !snapshot)" class="quiet" @click="toggleLive">{{ t(live ? 'liveStop' : 'liveStart') }}</button>
            </template>
            <p v-if="!live && !jpeg" class="hint">{{ t(selected.camera_port ? 'cameraEmpty' : 'cameraHelp') }}</p>
            <template v-if="!live && selected.camera_port">
              <button :disabled="locked || !snapshot" class="quiet" @click="capture">{{ t('capture') }}</button>
              <label class="check"><input type="checkbox" :checked="autoCamera" :disabled="locked || !snapshot" @change="toggleCamera">{{ t('autoCamera') }}</label>
            </template>
          </section>
        </div>

        <section v-if="snapshot" class="panel">
          <div class="heading section-tools">
            <h2>{{ t('cfs') }}</h2>
            <button class="quiet" :disabled="locked" @click="checkSync">{{ t('syncCheck') }}</button>
          </div>
          <p v-if="syncStatus" class="notice" role="status">{{ t(syncStatus) }}</p>
          <div v-if="spooler" class="spooler">
            <p class="hint" role="status">{{ t('spooler_' + spooler.state) }}</p>
            <p v-if="spooler.unplaced" class="hint">{{ t('spoolerUnplaced') }}</p>
            <p class="hint wrapped">{{ spoolerHelp }}</p>
            <p class="hint">{{ t('spoolerLimits') }}</p>
          </div>
          <p v-if="!snapshot.boxes.length && (!snapshot.external || syncStatus)" class="hint">{{ t('noModules') }}</p>
          <section v-for="box in snapshot.boxes" :key="box.id" class="cfs">
            <div class="heading">
              <h3>{{ t('module') }} {{ box.id + 1 }}</h3>
              <p class="hint" v-if="box.temperature != null || box.humidity != null">
                <span v-if="box.temperature != null">{{ fmt(box.temperature) }} °C</span>
                <span v-if="box.temperature != null && box.humidity != null"> · </span>
                <span v-if="box.humidity != null">{{ t('humidity') }} {{ fmt(box.humidity) }}%</span>
              </p>
            </div>
            <small v-if="box.connected === false">{{ t('unconfirmedModule') }}</small>
            <p v-if="!box.slots.length" class="hint">{{ t('noSlots') }}</p>
            <ul v-else class="slots">
              <li v-for="slot in box.slots" :key="slot.id">
                <div class="slot-title"><i v-if="slot.color" :style="{ backgroundColor: slot.color }"></i><span>{{ t('slot') }} {{ slot.id + 1 }}<template v-if="spooler"> · S{{ box.id * 4 + slot.id + 1 }}</template></span></div>
                <strong>{{ slot.state === 0 ? t('emptySlot') : slot.type || slot.name || t('unread') }}</strong>
                <small v-if="slot.name && slot.name !== slot.type">{{ slot.name }}</small>
                <small v-if="slot.profile && slot.state !== 0 && box.connected !== false">
                  {{ slot.profile.status === 'matched' ? slot.profile.name : t('profile_' + slot.profile.status) }}
                </small>
                <small v-if="slot.percent != null">{{ fmt(slot.percent) }}%</small>
                <small v-if="spooler && slot.spool" class="spool">#{{ slot.spool.id }} · {{ slot.spool.name }}<template v-if="slot.spool.grams != null"> · <span class="grams">{{ unit(slot.spool.grams, 'gram') }}</span></template></small>
                <small v-else-if="spooler && slot.spool_state">{{ t('spool_' + slot.spool_state) }}</small>
              </li>
            </ul>
          </section>
          <section v-if="snapshot.external" class="external">
            <h3>{{ t('external') }}</h3>
            <div class="slot-title">
              <i v-if="snapshot.external.color" :style="{ backgroundColor: snapshot.external.color }" aria-hidden="true"></i>
              <strong>{{ snapshot.external.state === 0 ? t('emptySlot') : snapshot.external.name || snapshot.external.type || t('unread') }}</strong>
              <span v-if="snapshot.external.percent != null">{{ fmt(snapshot.external.percent) }}%</span>
            </div>
            <small>{{ t('externalNote') }}</small>
          </section>
        </section>
        <section class="panel">
          <div class="heading section-tools">
            <h2>{{ t('project') }}</h2>
            <button class="quiet" :disabled="locked" @click="readProject">{{ t(project ? 'refreshProject' : 'compare') }}</button>
          </div>
          <template v-if="project?.status === 'ok' && project.slots.length">
            <p class="hint">{{ t('projectNote') }}</p>
            <ul class="slots">
              <li v-for="slot in project.slots" :key="slot.slot">
                <div class="slot-title"><i v-if="slot.color" :style="{ backgroundColor: slot.color }" aria-hidden="true"></i>{{ t('slot') }} {{ slot.slot }}</div>
                <strong>{{ slot.material || t('unread') }}</strong>
                <small v-if="slot.color">{{ slot.color }}</small>
                <small>{{ filamentMatch(slot) }}</small>
              </li>
            </ul>
          </template>
          <p v-else-if="project" class="hint" role="status">{{ t('noProject') }}</p>
        </section>

        <div class="grid">
          <section class="panel">
            <div class="heading section-tools">
              <h2>{{ t('printerInfo') }}</h2>
              <button class="quiet" :disabled="locked || !snapshot" @click="readInfo">{{ t('loadInfo') }}</button>
            </div>
            <dl v-if="printerInfo" class="facts">
              <div v-if="printerInfo.model"><dt>{{ t('model') }}</dt><dd>{{ printerInfo.model }}</dd></div>
              <div v-if="printerInfo.hostname"><dt>{{ t('hostname') }}</dt><dd>{{ printerInfo.hostname }}</dd></div>
              <div v-if="printerInfo.firmware_version"><dt>{{ t('software') }}</dt><dd>{{ printerInfo.firmware_version }}</dd></div>
              <div><dt>{{ t('printerState') }}</dt><dd>{{ t(printerInfo.state) }}</dd></div>
            </dl>
            <p v-if="printerInfo?.state_message" class="hint wrapped">{{ printerInfo.state_message }}</p>
          </section>
          <section class="panel">
            <div class="heading section-tools">
              <h2>{{ t('files') }}</h2>
              <button class="quiet" :disabled="locked || !snapshot" @click="readFiles">{{ t(printerFiles ? 'reloadFiles' : 'showFiles') }}</button>
            </div>
            <template v-if="printerFiles">
              <p v-if="printerFiles.truncated" class="hint" role="status">{{ t('limits') }}</p>
              <label v-if="printerFiles.files.length" class="filter">{{ t('filterFiles') }}
                <input v-model="fileFilter" type="search" maxlength="512">
              </label>
              <p v-if="!filteredFiles.length" class="hint" role="status">{{ t(printerFiles.files.length ? 'noMatches' : 'noFiles') }}</p>
              <ul v-else class="file-list">
                <li v-for="file in filteredFiles" :key="file.path">
                  <div>
                    <strong class="wrapped">{{ file.path }}</strong>
                    <small v-if="file.size_bytes != null || file.modified_at != null" class="file-facts">
                      <span v-if="file.size_bytes != null">{{ fileSize(file.size_bytes) }}</span>
                      <time v-if="file.modified_at != null" :datetime="new Date(file.modified_at * 1000).toISOString()">{{ new Date(file.modified_at * 1000).toLocaleDateString(locale) }}</time>
                    </small>
                  </div>
                  <button v-if="selected.protocol === 'moonraker'" type="button" class="quiet" :disabled="locked || !snapshot"
                    :aria-label="t('metadata') + ' · ' + file.path" @click="readMetadata(file.path)">{{ t('metadata') }}</button>
                </li>
              </ul>
              <section v-if="metadata && filteredFiles.some(file => file.path === metadata?.path)" class="metadata" aria-live="polite">
                <h3 class="wrapped">{{ metadata.path }}</h3>
                <dl class="facts">
                  <div v-if="metadata.estimated_seconds != null"><dt>{{ t('estimated') }}</dt><dd>{{ duration(metadata.estimated_seconds) }}</dd></div>
                  <div v-if="metadata.total_layers != null"><dt>{{ t('layers') }}</dt><dd>{{ fmt(metadata.total_layers) }}</dd></div>
                  <div v-if="metadata.filament_mm != null"><dt>{{ t('filament') }}</dt><dd>{{ unit(metadata.filament_mm, 'millimeter') }}</dd></div>
                  <div v-if="metadata.slicer"><dt>{{ t('slicer') }}</dt><dd>{{ metadata.slicer }}</dd></div>
                </dl>
                <p v-if="metadata.estimated_seconds == null && metadata.total_layers == null && metadata.filament_mm == null && !metadata.slicer" class="hint">{{ t('noMetadata') }}</p>
              </section>
            </template>
          </section>
        </div>
        <section class="panel">
          <div class="heading section-tools">
            <h2>{{ t('printHistory') }}</h2>
            <button class="quiet" :disabled="locked || !snapshot || historyLoading" @click="readHistory">
              {{ t(printHistory ? 'reloadHistory' : 'loadHistory') }}
            </button>
          </div>
          <p v-if="historyLoading" class="hint" role="status">{{ t('loadingHistory') }}</p>
          <p v-if="historyError" class="hint" role="alert">{{ t(historyError) }}</p>
          <template v-if="printHistory">
            <p v-if="printHistory.truncated" class="hint" role="status">{{ t('historyLimit') }}</p>
            <label v-if="printHistory.jobs.length" class="filter">{{ t('searchHistory') }}
              <input v-model="historyFilter" type="search" maxlength="160">
            </label>
            <p v-if="!filteredHistory.length" class="hint" role="status">{{ t(printHistory.jobs.length ? 'noMatches' : 'noHistory') }}</p>
            <ul v-else class="file-list">
              <li v-for="(job, index) in filteredHistory" :key="index">
                <div>
                  <strong class="wrapped">{{ job.name }}</strong>
                  <small class="file-facts">
                    <span>{{ t(job.state) }}</span>
                    <time v-if="job.started_at != null" :datetime="new Date(job.started_at * 1000).toISOString()">
                      {{ new Date(job.started_at * 1000).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' }) }}
                    </time>
                    <span v-if="job.duration_seconds != null">{{ duration(job.duration_seconds) }}</span>
                  </small>
                </div>
              </li>
            </ul>
          </template>
        </section>
      </template>
    </template>
    <template v-else-if="detail === 'settings'">
      <section class="panel">
        <div class="heading"><h2>{{ t('printers') }}</h2><button class="primary" :disabled="locked" @click="openForm()">{{ t('add') }}</button></div>
        <p class="hint">{{ t('uniqueNames') }}</p>
        <ul class="saved">
          <li v-for="printer in config.printers" :key="printer.id">
            <div><strong>{{ printer.label }}</strong><small>{{ t(printer.protocol) }}</small></div>
            <button :disabled="locked" class="quiet" @click="openForm(printer)">{{ t('edit') }}</button>
          </li>
        </ul>
        <template v-if="selected">
          <p id="target-help" class="notice">{{ t('targetHelp') }}</p>
          <label class="check"><input type="checkbox" :checked="selected.enabled" :disabled="locked" aria-describedby="target-help"
            @change="toggleControls">
            {{ t('controls') }} · {{ selected.label }}
          </label>
          <p class="hint">{{ t('controlHelp') }}</p>
          <template v-if="selected.protocol === 'moonraker'">
            <label class="check">
              <input type="checkbox" :checked="selected.send_enabled === true" :disabled="locked" aria-describedby="target-help send-help" @change="toggleSend">
              {{ t('sendSetting') }} · {{ selected.label }}
            </label>
            <p id="send-help" class="hint">{{ t('sendHelp') }}</p>
          </template>
          <button class="quiet destructive" :disabled="locked" @click="openRemove">{{ t('remove') }} · {{ selected.label }}</button>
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
        <label>{{ t('label') }}<input v-model.trim="form.label" required maxlength="60" autocomplete="off" aria-describedby="name-help"></label>
        <p id="name-help" class="hint">{{ t('uniqueNames') }}</p>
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
.connection small { display: block; }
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
.temps dt { flex: 1; }
.facts { display: grid; gap: 8px; margin: 0; }
.facts > div { min-width: 0; }
.facts dd { margin: 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.timing { display: flex; flex-wrap: wrap; gap: 10px 24px; }
.timing dd { font-weight: 700; }
.section-tools { flex-wrap: wrap; }
.wrapped { overflow-wrap: anywhere; }
.filter { display: grid; gap: 4px; min-width: 0; }
.file-list { display: grid; list-style: none; margin: 0; padding: 0; max-height: 22rem; overflow: auto; }
.file-list li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; justify-content: space-between; border-bottom: 1px solid var(--oui-border); padding: 8px 0; }
.file-list li > div { min-width: 0; }
.file-facts { display: flex; flex-wrap: wrap; gap: 8px; }
.metadata { display: grid; gap: 8px; background: var(--oui-inset); padding: 8px; border-radius: 8px; }
.slots, .saved { list-style: none; padding: 0; margin: 0; }
.slots { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 110px), 1fr)); gap: 8px; margin-top: 8px; }
.slots li { background: var(--oui-inset); border-radius: 8px; padding: 8px; overflow-wrap: anywhere; }
.slots small, .saved small { display: block; }
.slot-title { font-size: .78rem; color: var(--oui-muted); }
.slot-title i { width: 12px; height: 12px; border: 1px solid var(--oui-control-border); border-radius: 50%; }
.saved li { border-bottom: 1px solid var(--oui-border); padding: 8px 0; overflow-wrap: anywhere; }
.actions { flex-wrap: wrap; }
.notice { padding: 9px 12px; border-radius: 8px; background: var(--oui-info-bg); color: var(--oui-text); }
.notice.error { background: var(--oui-danger-bg); color: var(--oui-danger); }
figure { margin: 0; min-width: 0; }
.viewfinder { max-height: 280px; overflow: auto; border-radius: 8px; background: var(--oui-inset); }
.viewfinder:focus-visible { outline: 2px solid var(--oui-primary); }
.viewfinder :is(img, video) { display: block; width: 100%; max-height: 280px; object-fit: contain; }
.viewfinder.zoomed :is(img, video) { width: 200%; max-width: none; max-height: none; }
.spooler { display: grid; gap: 4px; }
.slots small.spool { color: var(--oui-text); font-weight: 700; }
.slots small.spool .grams { white-space: nowrap; }
.external { display: grid; gap: 5px; overflow-wrap: anywhere; }
figcaption { margin-top: 6px; }
dialog { margin: auto; max-width: min(420px, calc(100% - 24px)); }
dialog p { margin-top: 10px; overflow-wrap: anywhere; }
dialog .actions { justify-content: flex-end; margin-top: 16px; }
dialog::backdrop { background: rgb(0 0 0 / .58); }
</style>
