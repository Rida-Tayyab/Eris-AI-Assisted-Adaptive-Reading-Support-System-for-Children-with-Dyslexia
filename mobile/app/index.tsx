// The logo page, as an app opens: Pip and the name for a moment, then the app opens by itself on
// the list of readers. While the logo is up, the server is checked; if it cannot be reached, the
// page stays and offers "Try again".
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';

import { API_URL } from '../src/api/config';
import { checkHealth } from '../src/api/health';
import { AppText, BigButton, Pip, ScreenBackground } from '../src/components';
import { SPLASH_MS } from '../src/splash';
import { strings } from '../src/strings';

export default function HomeScreen() {
  const router = useRouter();
  const [unreachable, setUnreachable] = useState(false);
  // Only the newest check may act; leaving the screen counts as a newer one.
  const latest = useRef(0);

  /** Checks the server, waiting at least `minMs` so the logo is seen, then opens the app. */
  const open = useCallback(
    (minMs: number) => {
      const request = ++latest.current;
      const logoSeen = new Promise((resolve) => setTimeout(resolve, minMs));
      Promise.all([checkHealth(), logoSeen]).then(([ok]) => {
        if (request !== latest.current) return;
        if (ok) router.replace('/children');
        else setUnreachable(true);
      });
    },
    [router],
  );

  useEffect(() => {
    open(SPLASH_MS);
    return () => {
      latest.current += 1;
    };
  }, [open]);

  function retry() {
    setUnreachable(false);
    open(0);
  }

  return (
    <ScreenBackground>
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.column}>
          <Pip size={180} />
          <AppText variant="letter" center accessibilityRole="header">
            {strings.home.title}
          </AppText>
          <AppText variant="instruction" center>
            {strings.home.tagline}
          </AppText>
          {unreachable && (
            <>
              <AppText variant="instruction" center accessibilityRole="alert">
                {strings.home.unreachable(API_URL)}
              </AppText>
              <BigButton label={strings.actions.retry} onPress={retry} />
            </>
          )}
        </View>
      </ScrollView>
    </ScreenBackground>
  );
}

const styles = StyleSheet.create({
  content: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  column: { width: '100%', maxWidth: 420, alignItems: 'center', gap: 20 },
});
