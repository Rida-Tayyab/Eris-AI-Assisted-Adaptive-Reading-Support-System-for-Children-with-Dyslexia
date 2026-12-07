// SCRUM-192: nothing from backend/demo/ or the scripted mode reaches a real build.
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';

const globals = globalThis as unknown as { __DEV__: boolean };
const original = { dev: globals.__DEV__, fake: process.env.EXPO_PUBLIC_FAKE_API };

afterEach(() => {
  globals.__DEV__ = original.dev;
  process.env.EXPO_PUBLIC_FAKE_API = original.fake;
});

/** FAKE_API as a build with these settings would have it. */
function fakeApi(dev: boolean): boolean {
  globals.__DEV__ = dev;
  process.env.EXPO_PUBLIC_FAKE_API = '1';
  let value: boolean | undefined;
  jest.isolateModules(() => {
    value = require('../src/api/config').FAKE_API;
  });
  return value!;
}

test('a production build cannot be switched to scripted replies', () => {
  expect(fakeApi(false)).toBe(false);
  expect(fakeApi(true)).toBe(true); // the variable is read: the check above means something
});

// The dev tool, its seeded child and database, and its canned sentences.
const DEMO_ONLY = /reset_demo_database|seed_demo_child|backend\/demo|\/demo\/|eris_demo|segments\.json/i;

const root = path.join(__dirname, '..');
const sources = ['app', 'src'].flatMap((dir) =>
  readdirSync(path.join(root, dir), { recursive: true, encoding: 'utf8' })
    .filter((name) => /\.(tsx?|jsx?|json)$/.test(name))
    .map((name) => path.join(dir, name)),
);

test('the app never refers to the demo tool', () => {
  expect(sources.length).toBeGreaterThan(20);
  const found = sources.filter((file) => DEMO_ONLY.test(readFileSync(path.join(root, file), 'utf8')));
  expect(found).toEqual([]);
});
