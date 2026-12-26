export function pickerCustomEmojis(items, label) {
  return items.length ? [{
    id: 'custom',
    name: label,
    emojis: items.map(item => ({
      id: item.shortcode, name: item.shortcode, keywords: [item.shortcode], skins: [{src:item.url}],
    })),
  }] : [];
}

export function pickerEmojiValue(emoji) {
  return emoji?.src ? `:${emoji.id}:` : emoji?.native;
}

export function pickerTheme(theme) {
  return theme === 'purple' ? 'dark' : ['light','dark'].includes(theme) ? theme : 'auto';
}
