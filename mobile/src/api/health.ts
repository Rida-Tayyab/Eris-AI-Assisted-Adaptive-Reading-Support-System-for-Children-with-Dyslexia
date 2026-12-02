import { API_URL, FAKE_API, REQUEST_TIMEOUT_MS } from './config';
import { fakeFetch } from './fake';

/** True when the backend answers GET /health with {"status": "ok"}. Never throws. */
export async function checkHealth(): Promise<boolean> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const send = FAKE_API ? fakeFetch : fetch;
    const response = await send(`${API_URL}/health`, { signal: controller.signal });
    if (!response.ok) return false;
    const body = (await response.json()) as { status?: unknown };
    return body.status === 'ok';
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}
