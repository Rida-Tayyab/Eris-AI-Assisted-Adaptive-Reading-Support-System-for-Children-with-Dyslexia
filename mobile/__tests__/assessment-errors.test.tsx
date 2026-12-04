// Refusals a retry cannot change, and replies the app cannot read.
import { fireEvent, render, screen } from '@testing-library/react-native';

import { ApiError } from '../src/api/client';
import { Assessment } from '../src/assessment/Assessment';
import { initialState, reducer, type Request, viewOf } from '../src/assessment/runner';
import { send } from '../src/assessment/useAssessment';
import { strings } from '../src/strings';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
const mockReplace = jest.fn();
jest.mock('expo-router', () => ({ useRouter: () => ({ replace: mockReplace }) }));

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
  return { ok: status < 300, status, json: async () => body };
}

test.each<[string, Request]>([
  ['child_not_found', { id: 1, type: 'start', childId: 999 }],
  ['content_exhausted', { id: 1, type: 'start', childId: 1 }],
  ['session_not_found', { id: 1, type: 'next', sessionId: 5 }],
  ['session_not_found', { id: 1, type: 'finish', sessionId: 5 }],
  ['session_not_found', { id: 1, type: 'result', sessionId: 5 }],
])('%s on %j cannot be retried', (code, request) => {
  const waiting = { ...initialState(1), request };
  const state = reducer(waiting, { id: 1, type: 'failed', error: new ApiError(404, code, 'why') });

  expect(viewOf(state).screen).toBe('stuck');
  expect(reducer(state, { type: 'retry' })).toBe(state);
});

test('an unknown child gets a way back home instead of a retry', async () => {
  fetchMock.mockResolvedValue(answer(404, { detail: { code: 'child_not_found' } }));

  await render(<Assessment childId={999} />);
  expect(await screen.findByText(strings.assessment.stuck)).toBeTruthy();
  expect(screen.queryByText(strings.actions.retry)).toBeNull();

  await fireEvent.press(screen.getByText(strings.assessment.back));
  expect(mockReplace).toHaveBeenCalledWith('/');
});

// Since ASM-9 the server records: a mic check has no body, a listen names the item only.
const spoken = { item_id: 1, target: 'item' as const };

test.each<[string, Request, unknown]>([
  ['an empty start', { id: 1, type: 'start', childId: 1 }, null],
  ['a start without a step', { id: 1, type: 'start', childId: 1 }, {}],
  ['an empty next item', { id: 1, type: 'next', sessionId: 5 }, null],
  ['a step without an item', { id: 1, type: 'next', sessionId: 5 }, { kind: 'item' }],
  ['an empty mic check', { id: 1, type: 'micCheck', sessionId: 5 }, null],
  ['a mic check without a status', { id: 1, type: 'micCheck', sessionId: 5 }, {}],
  [
    'a passed mic check without the next step',
    { id: 1, type: 'micCheck', sessionId: 5 },
    { status: 'passed', next: null },
  ],
  ['an empty listen', { id: 1, type: 'listen', sessionId: 5, body: spoken }, null],
  ['an empty finish', { id: 1, type: 'finish', sessionId: 5 }, null],
  ['a result without a status', { id: 1, type: 'result', sessionId: 5 }, {}],
])('%s becomes a call that can be retried', async (_name, request, body) => {
  fetchMock.mockResolvedValue(answer(200, body));

  const reply = await send(request);

  expect(reply).toMatchObject({ type: 'failed', error: expect.any(ApiError) });
  const state = reducer({ ...initialState(1), request }, reply);
  expect(viewOf(state).screen).toBe('problem');
});
