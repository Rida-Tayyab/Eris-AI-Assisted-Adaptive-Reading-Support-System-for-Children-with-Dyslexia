import * as Speech from 'expo-speech';
import { useEffect, useRef, useState } from 'react';
import { Animated, Pressable } from 'react-native';

import { strings } from '../strings';
import { useTheme } from '../theme';
import { useLoop } from '../theme/motion';
import { AccentFill } from './AccentFill';
import { AppText } from './AppText';
import { SpeakerIcon } from './icons';

type Props = {
  /** What to read aloud: the item's `prompt.tts_text`. */
  text: string;
  /** The square gradient button with only the speaker. The label is still read by screen readers. */
  compact?: boolean;
};

/** Reads the instruction aloud, again and again. Pressing it while it speaks starts over. */
export function SpeakButton({ text, compact }: Props) {
  const { colors, shadows, touchTarget, radius, border, edgeWidth } = useTheme();
  const [playing, setPlaying] = useState(false);
  const mounted = useRef(true);
  const pulse = useLoop(playing, 1000);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      Speech.stop();
    };
  }, []);

  const speak = () => {
    const finished = () => {
      if (mounted.current) setPlaying(false);
    };
    Speech.stop();
    setPlaying(true);
    Speech.speak(text, { language: 'en', onDone: finished, onStopped: finished, onError: finished });
  };

  const filled = compact || playing;
  const ink = filled ? colors.onAccent : colors.accentDeep;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={strings.speak.replay}
      accessibilityState={{ busy: playing }}
      onPress={speak}
      style={({ pressed }) => ({
        minHeight: touchTarget.speakButton,
        minWidth: touchTarget.speakButton,
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 12,
        paddingHorizontal: compact ? 0 : 28,
        borderRadius: radius.speak,
        backgroundColor: filled ? colors.accent : colors.surface,
        borderWidth: filled ? edgeWidth : border.secondary,
        borderColor: filled ? colors.edge : colors.accent,
        boxShadow: shadows.accent,
        transform: [{ scale: pressed ? 0.95 : 1 }],
      })}
    >
      {filled ? <AccentFill radius={radius.speak} /> : null}
      <Animated.View
        style={{
          transform: [{ scale: pulse.interpolate({ inputRange: [0, 1], outputRange: [1, 1.2] }) }],
        }}
      >
        <SpeakerIcon size={compact ? 30 : 26} color={ink} />
      </Animated.View>
      {compact ? null : (
        <AppText variant="button" color={ink}>
          {strings.speak.replay}
        </AppText>
      )}
    </Pressable>
  );
}
