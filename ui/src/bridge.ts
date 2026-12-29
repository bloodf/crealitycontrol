type Reply = { type: 'reply'; id: number; result?: unknown; error?: string };
type Host = { onMessage(callback: (reply: Reply) => void): void; postMessage(message: unknown): void };
declare global { interface Window { orca?: Host } }

let sequence = 0;
let attached = false;
const waiting = new Map<number, (reply: Reply) => void>();

export function request<T>(type: string, args: Record<string, unknown> = {}): Promise<T> {
  const host = window.orca;
  if (!host) return Promise.reject(new Error('no_host'));
  if (!attached) {
    host.onMessage(reply => {
      if (reply?.type === 'reply') waiting.get(reply.id)?.(reply);
    });
    attached = true;
  }
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      waiting.delete(id);
      reject(new Error(type === 'run' ? 'command_unknown' : 'timeout'));
    }, 20_000);
    waiting.set(id, reply => {
      clearTimeout(timer);
      waiting.delete(id);
      if (reply.error) reject(new Error(reply.error));
      else resolve(reply.result as T);
    });
    try { host.postMessage({ type, id, args }); }
    catch {
      clearTimeout(timer);
      waiting.delete(id);
      reject(new Error('no_host'));
    }
  });
}

export type Printer = { id: string; label: string; protocol: string; port: number; camera_port: number; has_key: boolean; enabled: boolean; send_enabled: boolean };
export type Config = { revision: string; printers: Printer[]; selected: string };

function validPrinter(p: Printer) {
  return typeof p?.id === 'string' && !!p.id.trim() && typeof p.label === 'string' && !!p.label.trim()
    && (p.protocol === 'native' || p.protocol === 'moonraker')
    && Number.isInteger(p.port) && p.port > 0 && p.port <= 65535
    && Number.isInteger(p.camera_port) && p.camera_port >= 0 && p.camera_port <= 65535
    && typeof p.has_key === 'boolean' && typeof p.enabled === 'boolean'
    && typeof p.send_enabled === 'boolean' && (!p.send_enabled || p.protocol === 'moonraker');
}

export async function requestConfig(type = 'config', args = {}) {
  const result = await request<Config>(type, args);
  if (typeof result?.revision !== 'string' || !result.revision.trim()
      || !Array.isArray(result.printers) || !result.printers.every(validPrinter)) throw new Error('unexpected');
  const ids = new Set(result.printers.map(p => p.id));
  if (ids.size !== result.printers.length || (ids.size ? !ids.has(result.selected) : result.selected !== '')) {
    throw new Error('unexpected');
  }
  return result;
}
