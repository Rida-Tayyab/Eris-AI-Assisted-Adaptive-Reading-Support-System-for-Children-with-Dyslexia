// A screen with Pip and one short message: getting ready, please wait, try again.
import * as Speech from 'expo-speech';
import { useEffect } from 'react';
import { View } from 'react-native';

import { AppText, BigButton, Pip, ScreenBackground } from '../../components';
import { strings } from '../../strings';

type Props = {
  message: string;
  /** Shows a "Try again" button. */
  onRetry?: () => void;
};

export function MessageScreen({ message, onRetry }: Props) {
  useEffect(() => {
    Speech.speak(message, { language: 'en' });
    return () => {
      Speech.stop();
    };
  }, [message]);

  return (
    <ScreenBackground>
      <View
        accessibilityLiveRegion="polite"
        style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 24, padding: 24 }}
      >
        <Pip size={110} />
        <AppText variant="title" center accessibilityRole="header">
          {message}
        </AppText>
        {onRetry ? <BigButton label={strings.assessment.retry} onPress={onRetry} /> : null}
      </View>
    </ScreenBackground>
  );
}
