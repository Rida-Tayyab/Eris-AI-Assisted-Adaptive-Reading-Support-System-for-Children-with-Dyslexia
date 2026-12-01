import { StyleSheet, Text } from 'react-native';

import { API_URL } from '../api/config';
import { strings } from '../strings';

export type Connection = 'checking' | 'connected' | 'unreachable';

export function ConnectionStatus({ connection }: { connection: Connection }) {
  const message =
    connection === 'unreachable' ? strings.home.unreachable(API_URL) : strings.home[connection];

  return (
    <Text
      accessibilityRole={connection === 'unreachable' ? 'alert' : 'text'}
      style={[styles.text, styles[connection]]}
    >
      {message}
    </Text>
  );
}

const styles = StyleSheet.create({
  text: { fontSize: 20, textAlign: 'center' },
  checking: { color: '#555555' },
  connected: { color: '#1b7a3d' },
  unreachable: { color: '#b3261e' },
});
