import test from 'node:test';
import assert from 'node:assert/strict';
import { getAvatarColor } from '../src/utils/avatarColor.js';

test('getAvatarColor with empty string returns #5B8DEF', () => {
  assert.strictEqual(getAvatarColor(''), '#5B8DEF');
});

test('getAvatarColor with undefined returns #5B8DEF', () => {
  assert.strictEqual(getAvatarColor(undefined), '#5B8DEF');
});

test('getAvatarColor with specific names returns expected colors', () => {
  assert.strictEqual(getAvatarColor('Alice'), '#7289AB');
  assert.strictEqual(getAvatarColor('Аня'), '#6FAED9');
  assert.strictEqual(getAvatarColor('😀'), '#7289AB');
  assert.strictEqual(getAvatarColor('Alice'), '#7289AB');
});
