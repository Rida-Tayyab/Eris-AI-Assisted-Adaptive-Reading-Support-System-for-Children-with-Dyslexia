// Tests live outside app/, where Expo Router would treat them as screens.
import { act, fireEvent, render, screen } from '@testing-library/react-native';

import HomeScreen from '../app/index';
import { API_URL } from '../src/api/config';
import { SPLASH_MS } from '../src/splash';
import { strings } from '../src/strings';

const mockReplace = jest.fn();
// One object every time, like the real router.
const mockRouter = { replace: mockReplace };
jest.mock('expo-router', () => ({ useRouter: () => mockRouter }));

const fetchMock = jest.fn();
const realFetch = globalThis.fetch;

beforeEach(() => {
  jest.useFakeTimers();
  fetchMock.mockReset();
  mockReplace.mockReset();
  globalThis.fetch = fetchMock;
});

afterEach(() => jest.useRealTimers());

afterAll(() => {
  globalThis.fetch = realFetch;
});

function answer(status: number, body: unknown) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

const wait = (ms: number) => act(() => jest.advanceTimersByTimeAsync(ms));

test('shows the logo, then opens the app on its own once the server answers', async () => {
  fetchMock.mockResolvedValue(answer(200, { status: 'ok' }));

  await render(<HomeScreen />);

  expect(screen.getByText(strings.home.title)).toBeTruthy();
  expect(screen.getByText(strings.home.tagline)).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull(); // nothing to press
  await wait(SPLASH_MS - 100);
  expect(mockReplace).not.toHaveBeenCalled(); // the logo has not been up long enough yet

  await wait(200);

  expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/health`, expect.anything());
  expect(mockReplace).toHaveBeenCalledWith('/children');
});

test.each([
  ['the backend is down', () => Promise.reject(new TypeError('Network request failed'))],
  ['the backend answers with an error', () => Promise.resolve(answer(500, {}))],
  ['something else answers', () => Promise.resolve(answer(200, { hello: 'world' }))],
])('stays on the logo with "Try again" when %s', async (_case, respond) => {
  fetchMock.mockImplementation(respond);

  await render(<HomeScreen />);
  await wait(SPLASH_MS + 100);

  expect(screen.getByText(strings.home.unreachable(API_URL))).toBeTruthy();
  expect(screen.getByRole('button', { name: strings.actions.retry })).toBeTruthy();
  expect(mockReplace).not.toHaveBeenCalled();
});

test('"Try again" checks the server again and opens the app without another wait', async () => {
  fetchMock.mockRejectedValueOnce(new TypeError('Network request failed'));
  fetchMock.mockResolvedValue(answer(200, { status: 'ok' }));
  await render(<HomeScreen />);
  await wait(SPLASH_MS + 100);

  await fireEvent.press(screen.getByRole('button', { name: strings.actions.retry }));
  await wait(10);

  expect(screen.queryByText(strings.home.unreachable(API_URL))).toBeNull();
  expect(mockReplace).toHaveBeenCalledWith('/children');
});
