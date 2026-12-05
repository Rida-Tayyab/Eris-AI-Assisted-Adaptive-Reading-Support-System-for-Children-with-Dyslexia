// The app's one recorder. Expo web uses recorder.web.ts (the browser microphone); recording on
// a phone is its own ticket, so on iOS and Android there is no microphone yet and starting a
// take says so (the reading screen then asks for a grown-up).
import { MicUnavailable, type RecorderOptions, type Recording } from './types';

export { MicUnavailable, type RecorderOptions, type Recording } from './types';

export async function startRecording(_options: RecorderOptions = {}): Promise<Recording> {
  throw new MicUnavailable('Recording on a phone is not built yet.');
}
