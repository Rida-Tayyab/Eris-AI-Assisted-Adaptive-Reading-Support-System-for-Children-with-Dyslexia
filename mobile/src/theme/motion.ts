import { useEffect, useState, useSyncExternalStore } from 'react';
import { AccessibilityInfo, Animated, Easing, Platform } from 'react-native';

// The device's "reduce motion" setting, asked for once and shared by every animated piece.
// null means "not known yet".
let reduceMotion: boolean | null = null;
const listeners = new Set<() => void>();
let stopWatching: (() => void) | null = null;

function publish(value: boolean | null) {
  reduceMotion = value;
  listeners.forEach((listener) => listener());
}

function watch(): () => void {
  let watching = true;
  let changed = false;
  const subscription = AccessibilityInfo.addEventListener?.('reduceMotionChanged', (value) => {
    changed = true;
    publish(value);
  });
  AccessibilityInfo.isReduceMotionEnabled?.()
    .then((value) => {
      // A change reported while we were waiting is newer than this answer.
      if (watching && !changed) publish(value);
    })
    // If the setting cannot be read it stays unknown, and nothing moves.
    .catch(() => {});
  return () => {
    watching = false;
    subscription?.remove();
  };
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  stopWatching ??= watch();
  return () => {
    listeners.delete(listener);
    if (listeners.size > 0) return;
    stopWatching?.();
    stopWatching = null;
    // Nobody is listening for changes now, so the value could go stale.
    reduceMotion = null;
  };
}

const snapshot = () => reduceMotion;

/** Whether the device asks for less motion, or null while that is not yet known. */
export function useReducedMotion(): boolean | null {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

/**
 * A value that loops 0 → 1 → 0 while `running` is true. `delay` ms pass once, before the first
 * loop, so pieces with different delays keep the same rhythm. The value stays at 0 when `running`
 * is false, when the device asks for less motion, and until that setting is known.
 */
export function useLoop(running: boolean, duration: number, delay = 0): Animated.Value {
  const [value] = useState(() => new Animated.Value(0));
  const reducedMotion = useReducedMotion();
  const animate = running && reducedMotion === false;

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
    const animation = Animated.sequence([
      Animated.delay(delay),
      Animated.loop(Animated.sequence([step(1), step(0)])),
    ]);
    animation.start();
    return () => {
      animation.stop();
      value.setValue(0);
    };
  }, [animate, duration, delay, value]);

  return value;
}
