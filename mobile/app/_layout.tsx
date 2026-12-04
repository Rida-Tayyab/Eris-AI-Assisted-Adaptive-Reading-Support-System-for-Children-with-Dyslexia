import { Baloo2_700Bold } from '@expo-google-fonts/baloo-2/700Bold';
import { Baloo2_800ExtraBold } from '@expo-google-fonts/baloo-2/800ExtraBold';
import { Lexend_500Medium } from '@expo-google-fonts/lexend/500Medium';
import { Nunito_700Bold } from '@expo-google-fonts/nunito/700Bold';
import { Nunito_800ExtraBold } from '@expo-google-fonts/nunito/800ExtraBold';
import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';

import { ThemeProvider } from '../src/theme';

export default function RootLayout() {
  // The names here are the ones in `fonts` in src/theme/tokens.ts. The files ship with the app.
  const [loaded, error] = useFonts({
    Baloo2_700Bold,
    Baloo2_800ExtraBold,
    Lexend_500Medium,
    Nunito_700Bold,
    Nunito_800ExtraBold,
  });
  // Wait for the fonts so text does not jump. If they cannot load, carry on with the system font.
  if (!loaded && !error) return null;

  // wideSpacing and highContrast are off until an adult setting exists to turn them on.
  return (
    <ThemeProvider>
      <Stack screenOptions={{ headerShown: false }} />
      <StatusBar style="dark" />
    </ThemeProvider>
  );
}
