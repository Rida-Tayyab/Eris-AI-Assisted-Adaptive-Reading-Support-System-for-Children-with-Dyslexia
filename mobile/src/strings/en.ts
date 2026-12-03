// Every piece of text the app shows lives here. Screens and components never hard-code it.
// Keep the wording neutral and encouraging. A test (__tests__/strings.test.ts) checks this
// folder for banned words.
export const en = {
  // The walk-through shown with the fake API (a developer aid).
  fake: { start: 'Start sample steps', next: 'Next' },
  home: {
    title: 'Eris',
    checking: 'Checking the connection…',
    connected: 'connected',
    unreachable: (url: string) =>
      `Cannot reach the server at ${url}. Check that the backend is running, then reload.`,
  },
  actions: {
    next: 'Next',
    ok: 'OK',
  },
  feedback: {
    neutral: "Nice, let's keep going!",
  },
  listening: "I'm listening…",
  thinking: 'Let me think…',
  moveCloser: {
    title: "Let's get a bit closer",
    message: 'Move a little closer to the screen so I can hear you.',
  },
  tryAgain: {
    title: 'One more time?',
    message: "I didn't catch that. Let's try again.",
  },
  speak: {
    replay: 'Hear it again',
  },
  progress: {
    part: (stage: number) => `Part ${stage}`,
    itemOf: (item: number, total: number) => `Question ${item} of ${total}`,
  },
};
