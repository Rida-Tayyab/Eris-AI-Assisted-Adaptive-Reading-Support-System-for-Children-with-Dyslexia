import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';

import { strings } from '../src/strings';

// Words that must never appear in anything the app says. Stems match longer forms too
// ("dyslex" catches "dyslexia" and "dyslexic"). Adults may want more added over time.
const BANNED = [
  'dyslex',
  'disorder',
  'diagnos',
  'deficit',
  'impair',
  'disabilit',
  'wrong',
  'incorrect',
  'fail',
  'score',
];
const bannedPattern = new RegExp(`\\b(${BANNED.join('|')})\\w*`, 'gi');

const stringsDir = path.join(__dirname, '..', 'src', 'strings');
const files = readdirSync(stringsDir).filter((name) => /\.tsx?$/.test(name));

test('src/strings has files to check', () => {
  expect(files).toContain('en.ts');
});

test.each(files)('%s has no banned words', (file) => {
  const text = readFileSync(path.join(stringsDir, file), 'utf8');
  expect(text.match(bannedPattern) ?? []).toEqual([]);
});

test('the checker really catches banned words', () => {
  expect('This is a dyslexic child'.match(bannedPattern)).toEqual(['dyslexic']);
  expect('That is wrong, you failed'.match(bannedPattern)).toEqual(['wrong', 'failed']);
  expect("Nice, let's keep going!".match(bannedPattern)).toBeNull();
});

test('feedback to the child stays neutral', () => {
  expect(strings.feedback.neutral).toBe("Nice, let's keep going!");
});
