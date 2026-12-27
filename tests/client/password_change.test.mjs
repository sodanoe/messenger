import {test} from 'node:test';
import assert from 'node:assert/strict';
import {passwordChangeError} from '../../frontend/src/utils/passwordChange.js';

test('password change uses scalars and UTF-8 bytes, never normalizes secrets',()=>{
  const lengthError='Укажите старый пароль и новый от 6 символов до 72 байт';
  assert.equal(passwordChangeError('','abcdef','abcdef'),lengthError);
  assert.equal(passwordChangeError('old','😀😀😀','😀😀😀'),lengthError);
  assert.equal(passwordChangeError('old','😀'.repeat(18),'😀'.repeat(18)),null);
  assert.equal(passwordChangeError('old','😀'.repeat(19),'😀'.repeat(19)),lengthError);
  assert.equal(passwordChangeError('old','a'.repeat(72),'a'.repeat(72)),null);
  assert.equal(passwordChangeError('old','a'.repeat(73),'a'.repeat(73)),lengthError);
  assert.equal(passwordChangeError('old','abcde ','abcde'), 'Пароли не совпадают');
  assert.equal(passwordChangeError('old','abcde ','abcde '),null);
  assert.equal(passwordChangeError('old','abcdef','abcdef'),null);
});
