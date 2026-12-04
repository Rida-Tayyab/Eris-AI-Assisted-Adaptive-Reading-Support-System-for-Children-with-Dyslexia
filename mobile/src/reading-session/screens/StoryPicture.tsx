// The picture of the page a sentence starts on, across the top of the story page, as in the book.
import { useState } from 'react';
import { Image, View } from 'react-native';

import { API_URL } from '../../api/config';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import { readingLayout } from '../../theme/tokens';

/** The story page's width and its picture's height on a screen of this size (see readingLayout). */
export function storyPageSize(screenWidth: number, screenHeight: number) {
  const { reservedHeight, pictureMinHeight, pictureMaxHeight, pictureRatio } = readingLayout;
  const room = screenWidth - 2 * readingLayout.screenPadding;
  const maxWidth = Math.min(room, readingLayout.pageMaxWidth);
  const height = Math.min(
    Math.max(screenHeight - reservedHeight, pictureMinHeight),
    pictureMaxHeight,
    maxWidth / (pictureRatio * 0.85), // on a narrow screen, not much taller than its width allows
  );
  const width = Math.min(maxWidth, Math.max(readingLayout.pageMinWidth, height * pictureRatio));
  return { pageWidth: Math.round(width), pictureHeight: Math.round(height) };
}

/** `url` is the sentence's image_url, a path on the backend. Nothing is shown without one, or
 * when the picture cannot be loaded: the sentence is still there to read. */
export function StoryPicture({ url, height }: { url: string | null; height: number }) {
  const { colors } = useTheme();
  const [failed, setFailed] = useState<string | null>(null);
  if (!url || failed === url) return null;

  return (
    <View
      testID="story-picture"
      style={{ width: '100%', height, backgroundColor: colors.surface }}
    >
      <Image
        source={{ uri: `${API_URL}${url}` }}
        resizeMode="contain"
        onError={() => setFailed(url)}
        accessible
        accessibilityRole="image"
        accessibilityLabel={strings.reading.picture}
        style={{ flex: 1 }}
      />
    </View>
  );
}
