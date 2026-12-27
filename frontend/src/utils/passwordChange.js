/** Passwords are never trimmed or normalized. Match the existing server limits
 * in Unicode scalars and bcrypt's UTF-8 bytes, not JS UTF-16 code units. */
export function passwordChangeError(oldPassword,newPassword,confirmation) {
  if(!oldPassword||Array.from(newPassword).length<6||new TextEncoder().encode(newPassword).length>72)
    return 'Укажите старый пароль и новый от 6 символов до 72 байт';
  if(newPassword!==confirmation)return 'Пароли не совпадают';
  return null;
}
