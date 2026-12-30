import test from 'node:test';
import assert from 'node:assert/strict';
import {passwordChangeError} from '../../frontend/src/utils/passwordChange.js';
import {newPasswordError, NEW_PASSWORD_POLICY} from '../../frontend/src/utils/passwordPolicy.js';

test('new password policy measures Unicode scalars and UTF-8 bytes', () => {
  for (const invalid of ['a'.repeat(11),'😀'.repeat(11),'😀'.repeat(19),'a'.repeat(73),'a'.repeat(12)+'\ud800']) {
    assert.equal(newPasswordError(invalid),NEW_PASSWORD_POLICY);
    assert.equal(passwordChangeError('old',invalid,invalid),NEW_PASSWORD_POLICY);
  }
  for(const valid of ['a'.repeat(12),'😀'.repeat(12),'😀'.repeat(18),'a'.repeat(72),'é'.repeat(36),' abcdefghij ']) {
    assert.equal(newPasswordError(valid),null);
    assert.equal(passwordChangeError('old',valid,valid),null);
  }
  assert.equal(passwordChangeError('', 'a'.repeat(12),'a'.repeat(12)), 'Укажите текущий пароль');
  assert.equal(passwordChangeError('old',' abcdefghij ','abcdefghij'), 'Пароли не совпадают');
});
