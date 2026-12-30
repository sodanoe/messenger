/** New passwords only. No trimming, no Unicode normalization, exact UTF-8. */
export const NEW_PASSWORD_POLICY = 'Пароль: минимум 12 символов Unicode, максимум 72 байта UTF-8';
export function newPasswordError(value) {
  if (typeof value !== 'string') return NEW_PASSWORD_POLICY;
  const scalars = Array.from(value);
  // TextEncoder replaces lone surrogates, while the server rejects them.
  if (scalars.length < 12 || scalars.length > 72 ||
      scalars.some(scalar => {
        const point = scalar.codePointAt(0);
        return point >= 0xd800 && point <= 0xdfff;
      }) || new TextEncoder().encode(value).length > 72) return NEW_PASSWORD_POLICY;
  return null;
}
