// Expo puts EXPO_PUBLIC_* values into the app at build time, and only when they are read
// with this exact `process.env.NAME` form.
export const API_URL = (process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8000').replace(
  /\/+$/,
  '',
);

// "1": the app answers itself with scripted replies (see fake.ts); no backend is needed.
export const FAKE_API = process.env.EXPO_PUBLIC_FAKE_API === '1';

// How long to wait for the backend before treating it as down.
export const REQUEST_TIMEOUT_MS = 5000;
