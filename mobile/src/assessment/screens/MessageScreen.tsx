// A screen with Pip and one short message: getting ready, please wait, try again.
import { type ReactNode, useEffect } from 'react';
import { View } from 'react-native';

import { AppText, BigButton, Pip, ScreenBackground, ThinkingDots } from '../../components';
import { readAloud } from '../../speech';

type Props = {
  message: string;
  /** The one thing to do from here, if there is any. */
  action?: { label: string; onPress: () => void };
  /** A wait that can be long: bouncing dots show the app is still working. */
  thinking?: boolean;
  /** More buttons under the action (the end screen's). */
  children?: ReactNode;
  pipSize?: number;
};

export function MessageScreen({
  message,
  action,
  thinking = false,
  children,
  pipSize = 110,
}: Props) {
  useEffect(() => readAloud(message), [message]);

  return (
    <ScreenBackground>
      <View
        accessibilityLiveRegion="polite"
        style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 24, padding: 24 }}
      >
        <Pip size={pipSize} />
        <AppText variant="title" center accessibilityRole="header">
          {message}
        </AppText>
        {thinking ? <ThinkingDots /> : null}
        {action ? <BigButton {...action} /> : null}
        {children}
      </View>
    </ScreenBackground>
  );
}
