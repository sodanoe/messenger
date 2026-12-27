import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { inlineVideoType, MAX_INLINE_VIDEO_BYTES, isTechnicalVideoName, videoBlob, videoDimensions, videoNameParts } from '../../frontend/src/utils/inlineVideo.js';

const path='/media/2026/12/26/0123456789abcdef0123456789abcdef.bin';
const fixture=ext=>readFile(new URL('../fixtures/inline-video.'+ext,import.meta.url));
test('only bounded private MP4 and WebM attachments are eligible',()=>{
  const video={name:'Clip.MP4',url:path,size:120};
  assert.equal(inlineVideoType(video),'video/mp4');
  assert.equal(inlineVideoType({...video,name:'clip.webm'}),'video/webm');
  for(const bad of [{url:'https://example.test/a.mp4'},{url:path+'?x=1'},{url:path.replace('.bin','.jpg')},
    {name:'file.html.mp4.txt'},{name:'clip.m4a'},{size:MAX_INLINE_VIDEO_BYTES+1},{size:0},{size:NaN},{size:'100'}]) {
    assert.equal(inlineVideoType({...video,...bad}),null);
  }
});
test('opaque authenticated bytes become only a checked video blob',async()=>{
  for(const [ext,type] of [['mp4','video/mp4'],['webm','video/webm']]){
    const raw=await fixture(ext);
    const attachment={name:'fixture.'+ext,url:path,size:raw.length};
    const verified=await videoBlob(attachment,new Blob([raw],{type:'application/octet-stream'}));
    assert.equal(verified.type,type);
    assert.deepEqual(Buffer.from(await verified.arrayBuffer()),raw);
    await assert.rejects(videoBlob(attachment,new Blob([raw],{type:'text/html'})));
    await assert.rejects(videoBlob({...attachment,size:raw.length-1},new Blob([raw],{type:'application/octet-stream'})));
    await assert.rejects(videoBlob(attachment,new Blob([Buffer.alloc(raw.length)],{type:'application/octet-stream'})));
  }
});

test('video display preserves original names and ends with the actual extension',()=>{
  for (const [name,tail] of [
    ['AQO-long-file-LmN.mp4','LmN.mp4'], ['sample.WEBM','ple.WEBM'],
    ['a.mp4','.mp4'], ['🎥1📹2.mp4','1📹2.mp4'],
  ]) {
    const [start,end]=videoNameParts(name);
    assert.equal(start+end,name);
    assert.equal(end,tail);
  }
});

test('only long opaque video identifiers use a generic display label',()=>{
  for(const name of [
    'AQO'+'abcdefghij'.repeat(16)+'LmN.mp4',
    'AQMBgBhSgoX7FQ3dsAhs5diTE6m_Bptg51pzDGhDldQlQfzbKPX7i5PV64MNA8aL7ZgkksL1fCDrJyAQ1NtViLmDV_kNCGv.mp4',
    'abcdef0123456789'.repeat(4)+'.webm',
    'f'.repeat(64)+'.MP4',
  ])assert.equal(isTechnicalVideoName(name),true,name);
  for(const name of [
    'sample.mp4','AQO-short-id.mp4','Отчёт о городской поездке и длинное название видео.mp4',
    'my_long_and_meaningful_video_filename_for_a_whole_project_review_2026.webm',
    'A very long meaningful filename with words and a number 2026.mp4',
    'TheLongReadableCamelCaseVideoNameForTheProjectMeeting.mp4',
    '🎥_capture_2026.mp4',
  ])assert.equal(isTechnicalVideoName(name),false,name);
});

test('aspect dimensions come only from positive intrinsic media metadata',()=>{
  assert.deepEqual(videoDimensions(144,256),{width:144,height:256});
  assert.deepEqual(videoDimensions(192,192),{width:192,height:192});
  for(const bad of [[0,256],[NaN,256],[Infinity,256],[144,-1],[144.5,256],['144',256]])assert.equal(videoDimensions(...bad),null);
});
