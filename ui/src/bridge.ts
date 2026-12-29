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

export async function requestConfig<T extends { revision: string }>(type = 'config', args = {}) {
  const result = await request<T>(type, args);
  if (typeof result?.revision !== 'string' || !result.revision) throw new Error('unexpected');
  return result;
}
