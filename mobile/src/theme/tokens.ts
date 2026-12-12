// Design tokens for the child-facing screens: the "icy clay" (claymorphism) look. Components read
// these through useTheme(); they never hard-code a colour, size or shadow. Rules: mobile/DESIGN.md.

export type Palette = {
  background: string;
  /** Top-left and bottom-right of the screen gradient. */
  backgroundTop: string;
  backgroundBottom: string;
  /** Cards, tiles, secondary buttons. */
  surface: string;
  /** Pressed-in areas: disabled controls, dots still to come. */
  sunken: string;
  text: string;
  textMuted: string;
  accent: string;
  accentLight: string;
  accentDeep: string;
  accentSoft: string;
  onAccent: string;
  /** The small tick badge on a selected tile. It means "picked", never "correct". */
  success: string;
  /** Soft yellow decoration. */
  warm: string;
  shadowLight: string;
  shadowDark: string;
  /** Border round clay shapes. Invisible in the standard look, solid in high contrast. */
  edge: string;
  /** Dim backdrop behind a popup. */
  scrim: string;
};

export const standardPalette: Palette = {
  background: '#EAF4FB',
  backgroundTop: '#EAF7FF',
  backgroundBottom: '#DCEEFA',
  surface: '#F3FAFE',
  sunken: '#DCEEFA',
  text: '#1F3A4D',
  textMuted: '#5C7A8C',
  accent: '#4FB6E8',
  accentLight: '#8FD4F2',
  accentDeep: '#1E88C7',
  accentSoft: '#D7EFFA',
  onAccent: '#FFFFFF',
  success: '#52C7A0',
  warm: '#FFEFC2',
  shadowLight: 'rgba(255, 255, 255, 0.85)',
  shadowDark: 'rgba(158, 195, 219, 0.55)',
  edge: 'transparent',
  scrim: 'rgba(31, 58, 77, 0.45)',
};

export const highContrastPalette: Palette = {
  ...standardPalette,
  background: '#FFFFFF',
  backgroundTop: '#FFFFFF',
  backgroundBottom: '#FFFFFF',
  surface: '#FFFFFF',
  sunken: '#E6EEF3',
  text: '#000000',
  textMuted: '#1F3A4D',
  accent: '#0B5E8C',
  accentLight: '#0F6C9F',
  accentDeep: '#08496E',
  success: '#0F6B4F',
  edge: '#000000',
};

/** Font family names, as registered by useFonts() in app/_layout.tsx. */
export const fonts = {
  heading: 'Baloo2_700Bold',
  headingHeavy: 'Baloo2_800ExtraBold',
  body: 'Nunito_700Bold',
  bodyHeavy: 'Nunito_800ExtraBold',
  /** The story's own words on the reading screen: wide, plain letters made for reading. */
  story: 'Lexend_500Medium',
} as const;

/** Each text style: size in pt and which font. The smallest allowed sizes are in `minimumSize`. */
export const textStyles = {
  /** A single letter on its own (also letters inside a ChoiceTile). */
  letter: { size: 36, font: fonts.headingHeavy },
  /** A word the child reads. */
  word: { size: 32, font: fonts.heading },
  /** A story sentence on the reading screen (and a word from it shown on its own). */
  story: { size: 32, font: fonts.story },
  /** The text inside a word ChoiceTile. */
  choiceWord: { size: 24, font: fonts.heading },
  title: { size: 22, font: fonts.heading },
  instruction: { size: 20, font: fonts.body },
  button: { size: 18, font: fonts.heading },
  label: { size: 13, font: fonts.bodyHeavy },
} as const;

export type FontVariant = keyof typeof textStyles;

/** Rules from the task brief; the theme tests check the tokens against these. */
export const minimumSize = {
  letter: 32,
  word: 24,
  touchTarget: 64,
} as const;

export const touchTarget = {
  tile: 84,
  button: 64,
  buttonWidth: 140,
  speakButton: 72,
} as const;

export const spacing = { xs: 6, sm: 12, md: 16, lg: 24, xl: 32 } as const;

export const radius = { tile: 20, button: 22, speak: 26, popup: 30, pill: 999 } as const;

export const border = { secondary: 2.5, highContrast: 3 } as const;

/** Letter spacing as a share of the font size (em). */
export const tracking = { normal: 0, wide: 0.12 } as const;

/**
 * How a story sentence is laid out, and what the reading supports change: "Increase text size"
 * scales the words, "Increase letter and word spacing" widens the gaps (and letters, by `tracking`).
 */
export const readingLayout = {
  largerText: 1.25,
  wordGap: 12,
  wideWordGap: 26,
  lineGap: 14,
  /** The bar under the word being read (moving or paced highlight); shape as well as colour. */
  highlightBar: 4,
  /**
   * The story page, as in a picture book: the page's picture across the top, shown whole
   * (portrait or landscape), the sentence under it, under a slim bar of controls. The picture
   * gets the screen height the bar and the sentence do not need (reservedHeight), within these
   * bounds; the page is as wide as a typical story picture of that height (pictureRatio), within
   * pageMinWidth..pageMaxWidth and the screen.
   */
  reservedHeight: 290,
  pictureMinHeight: 160,
  pictureMaxHeight: 540,
  pictureRatio: 1.73,
  pageMinWidth: 640,
  pageMaxWidth: 960,
  screenPadding: 16,
  /** A passage read in one go: line height as a share of the text size, and the picture's height. */
  passageLineHeight: 1.7,
  passagePictureHeight: 260,
} as const;

/**
 * Clay shadows as CSS box-shadow strings (React Native and the web both read them):
 * a dark shadow down and right, a light one up and left. "sunken" is the pressed-in version.
 */
export function clayShadows({ shadowDark: dark, shadowLight: light }: Palette) {
  return {
    raised: `6px 6px 14px ${dark}, -6px -6px 14px ${light}`,
    accent: `6px 6px 16px ${dark}, -4px -4px 12px ${light}`,
    large: `10px 10px 22px ${dark}, -10px -10px 22px ${light}`,
    sunken: `inset 3px 3px 7px ${dark}, inset -3px -3px 7px ${light}`,
    small: `2px 2px 6px ${dark}`,
  };
}

export type ThemeOptions = {
  /** Wider letter spacing, for children who find tightly packed letters hard. */
  wideSpacing?: boolean;
  highContrast?: boolean;
};
