// The frame of a screen: backdrop, heading, a scrolling column and a way back.
import { type Href, useRouter } from 'expo-router';
import { type ReactNode } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { AppText } from './AppText';
import { BigButton } from './BigButton';
import { ScreenBackground } from './ScreenBackground';

type Props = {
  title: string;
  /** Where "Back" goes when there is no earlier screen (a page opened by its address).
   * null: the app's first page, with nothing to go back to, so no Back button. */
  backTo: Href | null;
  children: ReactNode;
};

export function Page({ title, backTo, children }: Props) {
  const router = useRouter();

  return (
    <ScreenBackground>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.column}>
          <AppText variant="title" center accessibilityRole="header">
            {title}
          </AppText>
          {children}
          {backTo && (
            <BigButton
              variant="secondary"
              label={strings.actions.back}
              onPress={() => (router.canGoBack() ? router.back() : router.replace(backTo))}
            />
          )}
        </View>
      </ScrollView>
    </ScreenBackground>
  );
}

const styles = StyleSheet.create({
  content: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  column: { width: '100%', maxWidth: 420, gap: 20 },
});
