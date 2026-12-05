import { render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import RootLayout from '../app/_layout';
import { AppText } from '../src/components';
import { createTheme, ThemeProvider } from '../src/theme';
import {
  fonts,
  highContrastPalette,
  minimumSize,
  standardPalette,
  textStyles,
  touchTarget,
} from '../src/theme/tokens';

// The fonts the root layout asks for (it then waits: "not loaded yet").
const mockUseFonts = jest.fn((_fonts: Record<string, unknown>) => [false, null]);
jest.mock('expo-font', () => ({
  useFonts: (requested: Record<string, unknown>) => mockUseFonts(requested),
}));

test('the app loads every font the theme names; the story is set in Lexend', async () => {
  await render(<RootLayout />);
  const requested = Object.keys(mockUseFonts.mock.calls[0][0]).sort();
  expect(requested).toEqual(Object.values(fonts).sort());
  expect(fonts.story).toMatch(/^Lexend_/);
});

test('type sizes meet the minimums for letters and words', () => {
  expect(textStyles.letter.size).toBeGreaterThanOrEqual(minimumSize.letter);
  expect(textStyles.word.size).toBeGreaterThanOrEqual(minimumSize.word);
  expect(textStyles.story.size).toBeGreaterThanOrEqual(minimumSize.word);
  expect(textStyles.choiceWord.size).toBeGreaterThanOrEqual(minimumSize.word);
});

test('every tap target is at least 64', () => {
  for (const size of Object.values(touchTarget)) {
    expect(size).toBeGreaterThanOrEqual(minimumSize.touchTarget);
  }
});

// WCAG contrast ratio between two #rrggbb colours.
function contrast(a: string, b: string) {
  const luminance = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

test('body text is readable in both looks', () => {
  for (const palette of [standardPalette, highContrastPalette]) {
    expect(contrast(palette.text, palette.surface)).toBeGreaterThanOrEqual(7);
    expect(contrast(palette.text, palette.background)).toBeGreaterThanOrEqual(7);
  }
});

test('in high contrast, text on the accent fill is readable too', () => {
  const { onAccent, accent, accentLight, accentDeep, surface } = highContrastPalette;
  expect(contrast(onAccent, accent)).toBeGreaterThanOrEqual(4.5);
  expect(contrast(onAccent, accentLight)).toBeGreaterThanOrEqual(4.5);
  expect(contrast(accentDeep, surface)).toBeGreaterThanOrEqual(4.5);
});

test('neither look uses red', () => {
  for (const palette of [standardPalette, highContrastPalette]) {
    for (const [name, value] of Object.entries(palette)) {
      const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(value);
      if (!hex) continue;
      const [r, g, b] = [1, 2, 3].map((i) => parseInt(hex[i], 16));
      // "Red" here means clearly redder than green and blue together.
      expect({ name, red: r > 150 && r > g + 80 && r > b + 80 }).toEqual({ name, red: false });
    }
  }
});

test('wide spacing makes letters sit further apart', () => {
  const normal = createTheme();
  const wide = createTheme({ wideSpacing: true });
  expect(wide.letterSpacing(40)).toBeGreaterThan(normal.letterSpacing(40));
  expect(wide.letterSpacing(40)).toBeCloseTo(4.8);
});

test('high contrast switches colours and adds edges', () => {
  expect(createTheme({ highContrast: true }).colors.text).toBe('#000000');
  expect(createTheme({ highContrast: true }).edgeWidth).toBeGreaterThan(0);
  expect(createTheme().colors.text).toBe(standardPalette.text);
  expect(createTheme().edgeWidth).toBe(0);
});

test('AppText follows the theme options', async () => {
  await render(
    <ThemeProvider wideSpacing highContrast>
      <AppText variant="word">because</AppText>
    </ThemeProvider>,
  );
  const style = StyleSheet.flatten(screen.getByText('because').props.style);
  expect(style.fontSize).toBe(textStyles.word.size);
  expect(style.fontFamily).toBe(textStyles.word.font);
  expect(style.letterSpacing).toBeCloseTo(textStyles.word.size * 0.12);
  expect(style.color).toBe('#000000');
});
