import { useEffect } from 'react';
import { Modal, View } from 'react-native';

import { readAloud } from '../speech';
import { strings } from '../strings';
import { useTheme } from '../theme';
import { AppText } from './AppText';
import { BigButton } from './BigButton';
import { Pip } from './Pip';

type Props = {
  visible: boolean;
  title: string;
  message: string;
  onClose: () => void;
  buttonLabel?: string;
};

/**
 * A gentle message from Pip, such as "move closer". It reads itself aloud when it opens, and the
 * wording never blames the child.
 */
export function FriendlyPopup({ visible, title, message, onClose, buttonLabel = strings.actions.ok }: Props) {
  const { colors, shadows, radius, edgeWidth } = useTheme();

  useEffect(() => {
    if (!visible) return;
    // The cleanup stops the popup's own message only, not a reading started after it.
    return readAloud(`${title}. ${message}`);
  }, [visible, title, message]);

  return (
    <Modal transparent animationType="fade" visible={visible} onRequestClose={onClose}>
      <View
        style={{
          flex: 1,
          alignItems: 'center',
          justifyContent: 'center',
          padding: 24,
          backgroundColor: colors.scrim,
        }}
      >
        <View
          accessibilityViewIsModal
          style={{
            width: '100%',
            maxWidth: 350,
            alignItems: 'center',
            gap: 14,
            padding: 24,
            borderRadius: radius.popup,
            backgroundColor: colors.surface,
            borderWidth: edgeWidth,
            borderColor: colors.edge,
            boxShadow: `0px 12px 30px ${colors.scrim}`,
          }}
        >
          <View style={{ boxShadow: shadows.raised, backgroundColor: colors.accentSoft, borderRadius: 52, padding: 14 }}>
            <Pip size={68} />
          </View>
          <AppText variant="title" center accessibilityRole="header">
            {title}
          </AppText>
          <AppText variant="instruction" center>
            {message}
          </AppText>
          <BigButton label={buttonLabel} onPress={onClose} />
        </View>
      </View>
    </Modal>
  );
}
