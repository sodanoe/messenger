import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { buildThirdPartyNotices } from '../../frontend/scripts/third_party_notices.mjs';

test('notices use installed lock versions and retain license and NOTICE files', () => {
  const root = mkdtempSync(join(tmpdir(), 'messenger-notice-test-'));
  try {
    const dir = join(root, 'node_modules', 'demo');
    mkdirSync(dir, {recursive:true});
    const lock = {packages:{'':{}, 'node_modules/demo':{version:'1.0.0',license:'MIT'}, 'node_modules/test-only':{version:'1.0.0',dev:true}}};
    writeFileSync(join(root,'package-lock.json'), JSON.stringify(lock));
    writeFileSync(join(dir,'package.json'), JSON.stringify({name:'demo',version:'1.0.0',license:'MIT'}));
    writeFileSync(join(dir,'LICENSE'), 'Synthetic MIT license');
    writeFileSync(join(dir,'NOTICE.txt'), 'Synthetic attribution');
    const rendered = buildThirdPartyNotices(root);
    assert.ok(rendered.includes('demo@1.0.0') && rendered.includes('Synthetic attribution') && rendered.includes('Synthetic MIT license'));
    assert.ok(!rendered.includes('test-only'));
    writeFileSync(join(dir,'package.json'), JSON.stringify({name:'demo',version:'2.0.0',license:'MIT'}));
    assert.throws(() => buildThirdPartyNotices(root), /version differs/);
    writeFileSync(join(dir,'package.json'), JSON.stringify({name:'demo',version:'1.0.0',license:'MIT'}));
    rmSync(join(dir,'LICENSE'));
    rmSync(join(dir,'NOTICE.txt'));
    assert.throws(() => buildThirdPartyNotices(root), /No reviewed license/);
  } finally { rmSync(root,{recursive:true,force:true}); }
});

test('includes emitted build runtime helpers and bundled dev modules, not unused dev tools', () => {
  const root = mkdtempSync(join(tmpdir(), 'messenger-notice-test-'));
  try {
    const packages = {'':{}};
    for (const name of ['vite', 'rolldown', 'emitted-helper', 'unused-build-tool']) {
      const location = 'node_modules/' + name;
      const dir = join(root, location);
      packages[location] = {version:'1.0.0',dev:true};
      mkdirSync(dir, {recursive:true});
      writeFileSync(join(dir,'package.json'), JSON.stringify({name,version:'1.0.0',license:'MIT'}));
      writeFileSync(join(dir,'LICENSE'), 'Synthetic MIT license');
    }
    writeFileSync(join(root,'package-lock.json'), JSON.stringify({packages}));
    const rendered = buildThirdPartyNotices(root, [join(root,'node_modules/emitted-helper/index.js')]);
    assert.ok(rendered.includes('vite@1.0.0') && rendered.includes('rolldown@1.0.0'));
    assert.ok(rendered.includes('emitted-helper@1.0.0') && !rendered.includes('unused-build-tool@1.0.0'));
  } finally { rmSync(root,{recursive:true,force:true}); }
});

test('rejects symlinked, empty or escaping notice paths', () => {
  const root = mkdtempSync(join(tmpdir(), 'messenger-notice-test-'));
  try {
    const dir = join(root, 'node_modules', 'demo');
    mkdirSync(dir, {recursive:true});
    const lock = {packages:{'':{}, 'node_modules/demo':{version:'1.0.0',license:'MIT'}}};
    writeFileSync(join(root,'package-lock.json'), JSON.stringify(lock));
    writeFileSync(join(dir,'package.json'), JSON.stringify({name:'demo',version:'1.0.0',license:'MIT'}));
    writeFileSync(join(root,'outside'), 'Synthetic outside file');
    symlinkSync(join(root,'outside'), join(dir,'LICENSE'));
    assert.throws(() => buildThirdPartyNotices(root), /Invalid license\/notice file/);
    rmSync(join(dir,'LICENSE'));
    writeFileSync(join(dir,'LICENSE'), '  ');
    assert.throws(() => buildThirdPartyNotices(root), /Empty license\/notice file/);
    lock.packages['../escaping'] = {version:'1.0.0'};
    writeFileSync(join(root,'package-lock.json'), JSON.stringify(lock));
    assert.throws(() => buildThirdPartyNotices(root), /Invalid package-lock path/);
  } finally { rmSync(root,{recursive:true,force:true}); }
});
