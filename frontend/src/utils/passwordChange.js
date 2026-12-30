import { newPasswordError } from './passwordPolicy.js';

/** Preserve current passwords; the new policy only applies to the new one. */
export function passwordChangeError(oldPassword,newPassword,confirmation) {
  if(!oldPassword)return 'Укажите текущий пароль';
  const policyError=newPasswordError(newPassword);
  if(policyError)return policyError;
  if(newPassword!==confirmation)return 'Пароли не совпадают';
  return null;
}
