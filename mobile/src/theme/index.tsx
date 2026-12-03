import { createContext, type ReactNode, useContext, useMemo } from 'react';

import {
  border,
  clayShadows,
  highContrastPalette,
  type Palette,
  radius,
  spacing,
  standardPalette,
  textStyles,
  type ThemeOptions,
  touchTarget,
  tracking,
} from './tokens';

export type Theme = {
  colors: Palette;
  shadows: ReturnType<typeof clayShadows>;
  textStyles: typeof textStyles;
  touchTarget: typeof touchTarget;
  spacing: typeof spacing;
  radius: typeof radius;
  border: typeof border;
  /** Width of the border round clay shapes: 0 unless high contrast is on. */
  edgeWidth: number;
  /** Letter spacing in points for text of the given font size. */
  letterSpacing: (size: number) => number;
  options: Required<ThemeOptions>;
};

export function createTheme({ wideSpacing = false, highContrast = false }: ThemeOptions = {}): Theme {
  const em = wideSpacing ? tracking.wide : tracking.normal;
  const colors = highContrast ? highContrastPalette : standardPalette;
  return {
    colors,
    shadows: clayShadows(colors),
    textStyles,
    touchTarget,
    spacing,
    radius,
    border,
    edgeWidth: highContrast ? border.highContrast : 0,
    letterSpacing: (size) => Math.round(size * em * 100) / 100,
    options: { wideSpacing, highContrast },
  };
}

const ThemeContext = createContext<Theme>(createTheme());

export function ThemeProvider({ children, ...options }: ThemeOptions & { children: ReactNode }) {
  const { wideSpacing, highContrast } = options;
  const theme = useMemo(() => createTheme({ wideSpacing, highContrast }), [wideSpacing, highContrast]);
  return <ThemeContext.Provider value={theme}>{children}</ThemeContext.Provider>;
}

export function useTheme(): Theme {
  return useContext(ThemeContext);
}
