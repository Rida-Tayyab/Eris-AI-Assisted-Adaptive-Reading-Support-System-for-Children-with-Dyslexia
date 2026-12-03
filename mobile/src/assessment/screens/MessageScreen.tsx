// A screen with Pip and one short message: getting ready, please wait, try again.
import * as Speech from 'expo-speech';
import { useEffect } from 'react';
import { View } from 'react-native';

import { AppText, BigButton, Pip, ScreenBackground } from '../../components';

type Props = {
  message: string;
  /** The one thing to do from here, if there is any. */
  action?: { label: string; onPress: () => void };
};

export function MessageScreen({ message, action }: Props) {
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
        {action ? <BigButton {...action} /> : null}
      </View>
    </ScreenBackground>
  );
}
