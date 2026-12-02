import { useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, Easing, Platform } from 'react-native';

/** True when the device asks for less motion. Animated pieces then stay still. */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);

  useEffect(() => {
    let onScreen = true;
    AccessibilityInfo.isReduceMotionEnabled?.()
      .then((value) => {
        if (onScreen) setReduced(value);
      })
      .catch(() => {});
    const subscription = AccessibilityInfo.addEventListener?.('reduceMotionChanged', setReduced);
    return () => {
      onScreen = false;
      subscription?.remove();
    };
  }, []);

  return reduced;
}

/**
 * A value that loops 0 → 1 → 0 while `running` is true, after `delay` ms.
 * It stays at 0 when `running` is false or the device asks for less motion.
 */
export function useLoop(running: boolean, duration: number, delay = 0): Animated.Value {
  const [value] = useState(() => new Animated.Value(0));
  const reducedMotion = useReducedMotion();
  const animate = running && !reducedMotion;

  useEffect(() => {
    if (!animate) {
      value.setValue(0);
      return;
    }
    const step = (toValue: number) =>
      Animated.timing(value, {
        toValue,
        duration: duration / 2,
        easing: Easing.inOut(Easing.ease),
        useNativeDriver: Platform.OS !== 'web',
      });
    const loop = Animated.loop(
      Animated.sequence([Animated.delay(delay), step(1), step(0)]),
    );
    loop.start();
    return () => {
      loop.stop();
      value.setValue(0);
    };
  }, [animate, duration, delay, value]);

  return value;
}
