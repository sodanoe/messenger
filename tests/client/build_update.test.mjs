import {test} from 'node:test';
import assert from 'node:assert/strict';
import {setup} from './support.mjs';
import {changedBuild, checkBuild, freshPageUrl, hasActiveComposerWork, hasUnsavedComposerWork} from '../../frontend/src/utils/buildUpdate.js';

const current = {version:'0.9.14',commit:'123456789abc'};

test('Version polling detects different product version or known commit, not malformed/unknown metadata', async() => {
  assert.equal(changedBuild(current,current),false);
  assert.equal(changedBuild(current,{...current,commit:'fedcba987654'}),true);
  assert.equal(changedBuild(current,{version:'0.9.15',commit:'unknown'}),true);
  assert.equal(changedBuild(current,{...current,commit:'unknown'}),false);
  assert.equal(changedBuild(current,{version:'<html>',commit:'evil'}),false);
  let requested;
  const remote={...current,version:'0.9.15'};
  const result=await checkBuild(current,{now:()=>123,fetcher:async(url,options)=>{
    requested={url,options};
    return Response.json(remote);
  }});
  assert.deepEqual(result,remote);
  assert.equal(requested.url,'/version.json?check=123');
  assert.equal(requested.options.cache,'no-store');
  assert.equal(await checkBuild(current,{fetcher:async()=>Response.json(current)}),null);
  assert.equal(await checkBuild(current,{fetcher:async()=>new Response(null,{status:503})}),undefined);
  assert.equal(await checkBuild(current,{fetcher:async()=>Response.json({version:'bad'})}),undefined);
});

test('Fresh navigation changes only the cache-busting query and preserves route and hash', () => {
  const url = new URL(freshPageUrl('https://messenger.test/chat?x=3#message-4',current,()=>123));
  assert.equal(url.origin,'https://messenger.test');
  assert.equal(url.pathname,'/chat');
  assert.equal(url.searchParams.get('x'),'3');
  assert.equal(url.searchParams.get('_app_update'),'0.9.14-123456789abc-123');
  assert.equal(url.hash,'#message-4');
});

test('Update protects active work and all unsent drafts without resetting tokens', async () => {
  const env = await setup();
  const state=env.get();
  assert.equal(hasActiveComposerWork(state),false);
  state.beginComposerOperation(state.sessionVersion);
  assert.equal(hasActiveComposerWork(env.get()),true);
  state.endComposerOperation(state.sessionVersion);
  assert.equal(hasActiveComposerWork(env.get()),false);
  assert.equal(hasUnsavedComposerWork({...state,inputRef:{current:{value:'draft'}}}),true);
  assert.equal(hasUnsavedComposerWork({...state,threadDrafts:{'11:22':{media:{id:5}}}}),true);
  assert.equal(hasUnsavedComposerWork({...state,failedSends:{11:[{content:'retry'}]}}),true);
  assert.equal(hasUnsavedComposerWork({...state,drafts:{11:'previous'},currentChat:{id:11},inputRef:{current:{value:''}}}),false);
  assert.equal(hasUnsavedComposerWork({...state,drafts:{22:'another'},currentChat:{id:11},inputRef:{current:{value:''}}}),true);
  assert.equal(hasUnsavedComposerWork({...state,drafts:{22:'another'},threadDrafts:{'11:22':{content:'reply'}}},true),false);
  assert.equal(hasUnsavedComposerWork({...state,threadDrafts:{'11:22':{content:'reply',retry:{id:5}}}},true),true);
  state.beginComposerOperation(state.sessionVersion);
  state.logout();
  assert.equal(hasActiveComposerWork(env.get()),false);
  env.get().beginComposerOperation(env.get().sessionVersion);
  env.get().endComposerOperation(state.sessionVersion);
  assert.equal(hasActiveComposerWork(env.get()),true);
});

test('Stale profile response cannot claim a different local account', async () => {
  const env = await setup();
  env.storage.set('msng_token','replacement-token');
  env.get().setMe({id:42});
  assert.equal(env.get().me.id,1);
});
