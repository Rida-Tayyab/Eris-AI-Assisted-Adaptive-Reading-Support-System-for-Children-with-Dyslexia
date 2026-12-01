// Every piece of text the app shows lives here. Screens and components never hard-code it.
// This is not a diagnostic tool: keep the wording free of diagnostic language.
export const strings = {
  // The walk-through shown with the fake API (a developer aid).
  fake: { start: 'Start sample steps', next: 'Next' },
  home: {
    title: 'Eris',
    checking: 'Checking the connection…',
    connected: 'connected',
    unreachable: (url: string) =>
      `Cannot reach the server at ${url}. Check that the backend is running, then reload.`,
  },
};
