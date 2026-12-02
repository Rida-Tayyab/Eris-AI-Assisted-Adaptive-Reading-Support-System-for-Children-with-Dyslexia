// Tests live outside app/, where Expo Router would treat them as screens.
import { render, screen } from '@testing-library/react-native';

import HomeScreen from '../app/index';
import { API_URL } from '../src/api/config';
import { strings } from '../src/strings';

const fetchMock = jest.fn();
const realFetch = globalThis.fetch;

beforeEach(() => {
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
});

afterAll(() => {
  globalThis.fetch = realFetch;
});

function answer(status: number, body: unknown) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

test('shows "connected" when /health answers ok', async () => {
  fetchMock.mockResolvedValue(answer(200, { status: 'ok' }));

  await render(<HomeScreen />);

  expect(await screen.findByText(strings.home.connected)).toBeTruthy();
  expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/health`, expect.anything());
});

test.each([
  ['the backend is down', () => Promise.reject(new TypeError('Network request failed'))],
  ['the backend answers with an error', () => Promise.resolve(answer(500, {}))],
  ['something else answers', () => Promise.resolve(answer(200, { hello: 'world' }))],
])('shows an error when %s', async (_case, respond) => {
  fetchMock.mockImplementation(respond);

  await render(<HomeScreen />);

  expect(await screen.findByText(strings.home.unreachable(API_URL))).toBeTruthy();
  expect(screen.queryByText(strings.home.connected)).toBeNull();
});
