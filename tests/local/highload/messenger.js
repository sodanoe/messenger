import http from 'k6/http';
import ws from 'k6/ws';
import { check, fail } from 'k6';
import { Counter, Rate, Trend } from 'k6/metrics';
import exec from 'k6/execution';

const base = __ENV.BASE_URL || '';
const maximum = Number(__ENV.MESSENGER_LOAD_MAX || '10');
const smoke = __ENV.MESSENGER_LOAD_SMOKE === '1';
const match = /^http:\/\/127\.0\.0\.1:(\d+)\/api\/v1$/.exec(base);
if (__ENV.MESSENGER_LOCAL_QA !== '1' || !match || Number(match[1]) < 1024 ||
    [8000,8001].includes(Number(match[1])) || ![3,10,25,50,100].includes(maximum)) {
  throw new Error('Refusing non-disposable load target. Use tests.local.runner load.');
}

const delivery = new Trend('messenger_ws_delivery_ms', true);
const confirmed = new Rate('messenger_self_delivery');
const duplicates = new Counter('messenger_ws_duplicate');
const protocolErrors = new Counter('messenger_ws_protocol_error');

const stageTargets = [10,25,50,100].filter(n => n <= maximum);
if (!stageTargets.length) stageTargets.push(maximum);
export const options = {
  scenarios: { local_chat: {
    executor:'ramping-vus', startVUs:0, gracefulRampDown:'15s',
    stages: smoke ? [
      {duration:'3s',target:maximum},{duration:'15s',target:maximum},{duration:'4s',target:0},
    ] : [
      ...stageTargets.map(target=>({duration:'25s',target})),
      {duration:'35s',target:maximum},{duration:'10s',target:0},
    ],
  } },
  thresholds: {
    'http_req_failed{phase:load}': ['rate<0.01'],
    'http_req_duration{phase:load}': ['p(95)<500','p(99)<1500'],
    'messenger_ws_delivery_ms': ['p(95)<1000'],
    'messenger_self_delivery': ['rate>0.99'],
    'messenger_ws_duplicate': ['count==0'],
    'messenger_ws_protocol_error': ['count==0'],
  },
  setupTimeout:'4m',
  discardResponseBodies:false,
};

function params(token,phase='load') {
  return {headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},tags:{phase}};
}
function send(path,data,token,phase) {
  return http.post(base+path,JSON.stringify(data),params(token,phase));
}
function successful(response,label) {
  if (response.status < 200 || response.status >= 300) fail(label+' failed with HTTP '+response.status);
  return response.json();
}
export function setup() {
  const admin=successful(send('/auth/login',{username:__ENV.ADMIN_USERNAME,password:__ENV.ADMIN_PASSWORD},null,'setup'),'admin').access_token;
  const users=[];
  for (let i=0;i<maximum;i++) {
    const invite=successful(send('/auth/invite',{},admin,'setup'),'invite').code;
    const token=successful(send('/auth/register',{
      username:'load_qa_'+i+'_'+Date.now(),password:__ENV.ADMIN_PASSWORD,invite_code:invite,
    },null,'setup'),'registration').access_token;
    const profile=successful(http.get(base+'/users/me',params(token,'setup')),'profile');
    users.push({token,id:profile.id});
  }
  for (let i=0;i<users.length;i+=10) {
    const members=users.slice(i,i+10);
    const group=successful(send('/chats/group',{name:'Load group '+i,member_ids:members.slice(1).map(u=>u.id)},
                                    members[0].token,'setup'),'group');
    for (const user of members) user.chat=group.id;
  }
  return users;
}
export default function(users) {
  const user=users[exec.vu.idInTest-1];
  if (!user) fail('No dedicated user for this VU');
  const ticket=send('/auth/ws/ticket',{},user.token,'load');
  if (!check(ticket,{'WS ticket issued':r=>r.status===200})) return;
  const active=new Set(), seen=new Set(), pending=new Set();
  duplicates.add(0); protocolErrors.add(0);
  let ready=false, sequence=0;
  const url=base.replace(/^http:/,'ws:')+'/ws?ticket='+encodeURIComponent(ticket.json().ticket);
  const response=ws.connect(url,{tags:{phase:'load'}},socket=>{
    socket.on('open',()=>socket.send('ping:sync'));
    socket.on('error',()=>protocolErrors.add(1));
    socket.on('message',raw=>{
      try {
        const event=JSON.parse(raw);
        if (event.type==='pong') ready=true;
        if (event.type!=='new_message' || event.chat_id!==user.chat || event.replay) return;
        const parts=event.content?.split('|');
        if (parts?.[0]!=='loadqa') return;
        if (seen.has(event.id)) duplicates.add(1);
        seen.add(event.id);
        const sent=Number(parts[1]);
        if (Number.isFinite(sent)) delivery.add(Math.max(0,Date.now()-sent));
        if (event.sender_id===user.id) pending.delete(event.id);
      } catch (_) { protocolErrors.add(1); }
    });
    socket.setInterval(()=>{
      if (!ready || sequence>=4) return;
      sequence++;
      const number=exec.vu.idInTest*100000000+exec.vu.iterationInScenario*1000+sequence;
      const client_id='00000000-0000-4000-8000-'+number.toString(16).padStart(12,'0');
      const content='loadqa|'+Date.now()+'|'+client_id;
      const result=send('/chats/'+user.chat+'/messages',{content,client_id},user.token,'load');
      if (check(result,{'message accepted':r=>r.status===201})) {
        const sent=result.json();
        active.add(sent.id);
        if (!seen.has(sent.id)) pending.add(sent.id);
      }
      const history=http.get(base+'/chats/'+user.chat+'/messages?scope=timeline&mark_read=false&limit=20',params(user.token));
      check(history,{'history readable':r=>r.status===200});
    },2000);
    socket.setTimeout(()=>socket.close(),12000);
  });
  check(response,{'WS upgraded':r=>r&&r.status===101});
  if (!active.size) confirmed.add(false);
  for (const id of active) confirmed.add(!pending.has(id));
}
