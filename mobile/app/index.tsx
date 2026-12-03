import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { FAKE_API } from '../src/api/config';
import { checkHealth } from '../src/api/health';
import { BigButton } from '../src/components/BigButton';
import { type Connection, ConnectionStatus } from '../src/components/ConnectionStatus';
import { FakeWalkthrough } from '../src/components/FakeWalkthrough';
import { strings } from '../src/strings';

export default function HomeScreen() {
  const [connection, setConnection] = useState<Connection>('checking');

  useEffect(() => {
    let onScreen = true;
    checkHealth().then((ok) => {
      if (onScreen) setConnection(ok ? 'connected' : 'unreachable');
    });
    return () => {
      onScreen = false;
    };
  }, []);

  return (
    <View style={styles.screen}>
      <Text accessibilityRole="header" style={styles.title}>
        {strings.home.title}
      </Text>
      <ConnectionStatus connection={connection} />
      {connection === 'connected' && (
        <BigButton label={strings.children.choose} onPress={() => router.push('/children')} />
      )}
      {FAKE_API && <FakeWalkthrough />}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
    gap: 16,
    backgroundColor: '#ffffff',
  },
  title: { fontSize: 40, fontWeight: 'bold' },
});
