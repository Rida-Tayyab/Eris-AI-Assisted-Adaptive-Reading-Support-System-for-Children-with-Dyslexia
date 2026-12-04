// The picture of the page a sentence starts on, above the sentence, as in the book.
import { useState } from 'react';
import { Image, View } from 'react-native';

import { API_URL } from '../../api/config';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import { readingLayout } from '../../theme/tokens';

/** `url` is the sentence's image_url, a path on the backend. Nothing is shown without one, or
 * when the picture cannot be loaded: the sentence is still there to read. */
export function StoryPicture({ url }: { url: string | null }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  const [failed, setFailed] = useState<string | null>(null);
  if (!url || failed === url) return null;

  return (
    <View
      testID="story-picture"
      style={{
        width: '100%',
        maxWidth: readingLayout.pictureMaxWidth,
        height: readingLayout.pictureHeight,
        padding: 8,
        borderRadius: radius.popup,
        backgroundColor: colors.surface,
        borderWidth: edgeWidth,
        borderColor: colors.edge,
        boxShadow: shadows.large,
        overflow: 'hidden',
      }}
    >
      <Image
        source={{ uri: `${API_URL}${url}` }}
        resizeMode="contain"
        onError={() => setFailed(url)}
        accessible
        accessibilityRole="image"
        accessibilityLabel={strings.reading.picture}
        style={{ flex: 1, borderRadius: radius.popup - 8 }}
      />
    </View>
  );
}
