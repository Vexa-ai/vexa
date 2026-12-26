/** The whole worker as an operator's private image starts it: bot.mjs in its own process, the real
 * native subprocess, and a stand-in for the SDK addon. The control plane, Redis and STT are local
 * stubs on the real transports, so what is asserted is what meeting-api and the collector receive. */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createHmac} from 'node:crypto';
import {copyFileSync,existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {createServer as createHttp} from 'node:http';
import {createServer as createTcp} from 'node:net';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {meetingIdOf} from '../backend.mjs';
import {readCredentials,signMeetingJwt} from '../credentials.mjs';

const ENTRY=fileURLToPath(new URL('../bot.mjs',import.meta.url));
const SECRET='stand-in-client-secret-value',CLIENT='stand-in-client-id',PASSCODE='pass-4711';
const listen=server=>new Promise(resolve=>server.listen(0,'127.0.0.1',()=>resolve(server.address().port)));
const until=async(what,check,ms=20000)=>{const end=Date.now()+ms;for(;;){const got=check();if(got)return got;if(Date.now()>end)throw Error(`timed out waiting for ${what}`);await new Promise(r=>setTimeout(r,15));}};

/** Enough of Redis for the bot: every command is recorded, SUBSCRIBE registers, PUBLISH delivers. */
function redisStub(){
 const commands=[],subscribers=new Map();
 const bulk=s=>`$${Buffer.byteLength(s)}\r\n${s}\r\n`;
 const server=createTcp(socket=>{
  let buffer=Buffer.alloc(0);socket.on('error',()=>{});
  const next=()=>{                                        // one RESP array of bulk strings, or undefined
   let at=0;const line=()=>{const end=buffer.indexOf('\r\n',at);if(end<0)return;const s=buffer.toString('utf8',at,end);at=end+2;return s;};
   const head=line();if(!head)return;const args=[];
   for(let i=0;i<Number(head.slice(1));i++){const size=line();if(size===undefined)return;const n=Number(size.slice(1));if(buffer.length<at+n+2)return;args.push(buffer.toString('utf8',at,at+n));at+=n+2;}
   buffer=buffer.subarray(at);return args;
  };
  socket.on('data',data=>{
   buffer=Buffer.concat([buffer,data]);
   for(let args;(args=next());){
    commands.push(args);const name=args[0].toUpperCase();
    if(name==='SUBSCRIBE'){subscribers.set(args[1],socket);socket.write(`*3\r\n${bulk('subscribe')}${bulk(args[1])}:1\r\n`);}
    else if(name==='XADD')socket.write(bulk('1-0'));
    else if(name==='PUBLISH')socket.write(':1\r\n');
    else if(name==='PING')socket.write('+PONG\r\n');
    else socket.write('+OK\r\n');
   }
  });
 });
 return {server,commands,subscribers,
  publish(channel,message){subscribers.get(channel).write(`*3\r\n${bulk('message')}${bulk(channel)}${bulk(message)}`);},
  stream:()=>commands.filter(c=>c[0].toUpperCase()==='XADD').map(c=>JSON.parse(c[c.indexOf('payload')+1]))};
}

/** STT: the two people are told apart by the sign of the audio, so a mixed-up channel shows. */
function sttStub(){
 return createHttp((req,res)=>{
  const parts=[];req.on('data',d=>parts.push(d));req.on('end',()=>{
   const body=Buffer.concat(parts),riff=body.indexOf('RIFF');let sum=0;
   if(riff<0){res.statusCode=400;res.end('unsupported format');return;}      // the client falls back from FLAC once
   for(let i=riff+44;i<riff+44+3200;i+=2)sum+=body.readInt16LE(i);
   const text=sum>0?'The first person is speaking now.':'A second person answers at once.';
   res.setHeader('content-type','application/json');
   res.end(JSON.stringify({text,language:'en',language_probability:0.99,duration:2,segments:[{start:0,end:2,text,no_speech_prob:0.01,avg_logprob:-0.1,compression_ratio:1}]}));
  });
 });
}

async function start(t,{env={},inv={},files=[],secretFile=true}={}){
 const dir=mkdtempSync(join(tmpdir(),'sdk-bot-test-'));
 copyFileSync(new URL('./fixtures/stand-in-sdk.cjs',import.meta.url),join(dir,'addon.cjs'));
 writeFileSync(join(dir,'libmeetingsdk.so'),'stand-in');
 writeFileSync(join(dir,'secret'),`${SECRET}\n`);
 const host=name=>writeFileSync(join(dir,name),'');files.forEach(host);
 const events=[],redis=redisStub(),stt=sttStub();
 const control=createHttp((req,res)=>{let body='';req.on('data',d=>body+=d);req.on('end',()=>{try{events.push(JSON.parse(body));}catch{}res.setHeader('content-type','application/json');res.end('{}');});});
 const [redisPort,sttPort,controlPort]=await Promise.all([listen(redis.server),listen(stt),listen(control)]);
 const invocation={platform:'zoom',meetingUrl:'https://zoom.us/j/12345678901',nativeMeetingId:'12345678901',passcode:PASSCODE,botName:'Notes',
  meeting_id:77,connectionId:'conn-1',token:'h.p.s',redisUrl:`redis://127.0.0.1:${redisPort}`,meetingApiCallbackUrl:`http://127.0.0.1:${controlPort}/lifecycle`,
  transcribeEnabled:true,transcriptionServiceUrl:`http://127.0.0.1:${sttPort}/v1/audio/transcriptions`,transcriptionServiceToken:'stt',language:'en',automaticLeave:{waitingRoomTimeout:15000},...inv};
 let output='';
 const child=spawn(process.execPath,[ENTRY],{stdio:['ignore','pipe','pipe'],env:{PATH:process.env.PATH,HOME:dir,
  VEXA_BOT_CONFIG:JSON.stringify(invocation),ZOOM_SDK_DIR:dir,ZOOM_SDK_ADDON:join(dir,'addon.cjs'),ZOOM_CLIENT_ID:CLIENT,
  ...(secretFile?{ZOOM_CLIENT_SECRET_FILE:join(dir,'secret')}:{}),...env}});
 child.stdout.on('data',d=>output+=d);child.stderr.on('data',d=>output+=d);
 const exited=new Promise(resolve=>child.on('exit',(code,signal)=>resolve({code,signal})));
 t.after(async()=>{child.kill('SIGKILL');await exited;for(const s of [redis.server,stt,control]){s.closeAllConnections?.();s.close();}rmSync(dir,{recursive:true,force:true});});
 const statuses=()=>events.map(e=>e.status);
 return {child,exited,events,statuses,redis,host,
  has:name=>existsSync(join(dir,name)),read:name=>readFileSync(join(dir,name),'utf8'),
  reached:status=>until(status,()=>events.find(e=>e.status===status)).catch(e=>{throw Error(`${e.message}\n${output}`);}),
  segments:()=>redis.stream().filter(p=>p.type==='transcription').flatMap(p=>p.segments),
  /** Nothing the operator or the meeting holds secret in a log, a lifecycle event or a record. */
  noSecrets(){
   const seen=output+JSON.stringify(events)+JSON.stringify(redis.commands);
   const jwt=existsSync(join(dir,'jwt'))?readFileSync(join(dir,'jwt'),'utf8'):undefined;
   for(const secret of [SECRET,CLIENT,PASSCODE,dir,jwt])if(secret)assert.ok(!seen.includes(secret),`leaked: ${secret}`);
  }};
}

test('request, waiting room, admission, two people at once, transcript, stop',async t=>{
 const bot=await start(t);
 await bot.reached('joining');
 bot.host('waiting-room');await bot.reached('awaiting_admission');
 assert.ok(!bot.statuses().includes('active'));
 bot.host('admit');await bot.reached('active');
 const people=()=>new Set(bot.segments().filter(s=>s.text).map(s=>s.speaker));
 await until('both speakers in the stream',()=>people().size===2);
 bot.redis.publish('bot_commands:meeting:77',JSON.stringify({action:'leave'}));
 const last=await bot.reached('completed');
 assert.equal(last.completion_reason,'stopped');
 assert.deepEqual(await bot.exited,{code:0,signal:null});
 assert.deepEqual(bot.statuses(),['joining','awaiting_admission','active','completed']);
 const said=name=>bot.segments().filter(s=>s.speaker===name&&s.completed);
 assert.ok(said('Ada').length&&said('Ada').every(s=>s.text.includes('first person')));
 assert.ok(said('Grace').length&&said('Grace').every(s=>s.text.includes('second person')));
 // The SDK's own participant id is the speaker key; no page indicator is claimed as the source.
 assert.ok(said('Ada').every(s=>s.speaker_key.startsWith('sdk-41:')&&s.source===undefined));
 assert.ok(said('Grace').every(s=>s.speaker_key.startsWith('sdk-57:')&&s.source===undefined));
 assert.ok(said('Ada').every(s=>Math.abs(Date.parse(s.absolute_start_time)-Date.now())<60000));
 assert.equal(last.stt_fault,undefined);
 assert.ok(bot.has('left')&&bot.has('cleaned'));
 // What reached the SDK: the JWT signed with the operator's secret, the meeting, and no secret.
 const joined=JSON.parse(bot.read('joined.json'));
 assert.equal(joined.meetingNumber,'12345678901');assert.equal(joined.password,PASSCODE);assert.equal(joined.displayName,'Notes');
 const [head,claims,signature]=bot.read('jwt').split('.');
 assert.equal(signature,createHmac('sha256',SECRET).update(`${head}.${claims}`).digest('base64url'));
 bot.noSecrets();
});

test('SIGTERM ends an active meeting through the same stop',async t=>{
 const bot=await start(t,{files:['admit']});
 await bot.reached('active');bot.child.kill('SIGTERM');
 assert.equal((await bot.reached('completed')).completion_reason,'stopped');
 assert.equal((await bot.exited).code,0);assert.ok(bot.has('left')&&bot.has('cleaned'));
});

test('a stop in the waiting room withdraws the request',async t=>{
 const bot=await start(t,{files:['waiting-room']});
 await bot.reached('awaiting_admission');
 bot.redis.publish('bot_commands:meeting:77',JSON.stringify({action:'leave'}));
 const last=await bot.reached('failed');
 assert.equal(last.completion_reason,'stopped');assert.equal(last.failure_stage,'awaiting_admission');
 assert.equal((await bot.exited).code,0);assert.ok(bot.has('left')&&bot.has('cleaned'));
});

test('removed by the host',async t=>{
 const bot=await start(t,{files:['admit']});
 await bot.reached('active');await until('a segment',()=>bot.segments().length);
 bot.host('end');
 assert.equal((await bot.reached('completed')).completion_reason,'evicted');
 assert.deepEqual(await bot.exited,{code:0,signal:null});bot.noSecrets();
});

test('refused from the waiting room',async t=>{
 const bot=await start(t,{files:['waiting-room']});
 await bot.reached('awaiting_admission');bot.host('refuse');
 const last=await bot.reached('failed');
 assert.equal(last.completion_reason,'awaiting_admission_rejected');assert.equal(last.failure_stage,'awaiting_admission');
 assert.equal(last.reason,'zoom-sdk: join_failed (code 7)');
 assert.equal(last.join_evidence.attribution,'host_action');
 assert.equal((await bot.exited).code,1);assert.equal(bot.segments().length,0);bot.noSecrets();
});

test('nobody answers in the waiting room',async t=>{
 const bot=await start(t,{files:['waiting-room'],inv:{automaticLeave:{waitingRoomTimeout:600}}});
 const last=await bot.reached('failed');
 assert.equal(last.completion_reason,'awaiting_admission_timeout');
 assert.equal(last.join_evidence.reason,'awaiting_admission_timeout');assert.ok(bot.has('left'));
});

test('recording not allowed: the bot stays, then ends on silence with the fault on record',{timeout:60000},async t=>{
 const bot=await start(t,{files:['admit','deny-recording'],inv:{automaticLeave:{everyoneLeftTimeout:24000}}});
 await bot.reached('active');
 const last=await until('completed',()=>bot.events.find(e=>e.status==='completed'),50000);
 assert.equal(last.completion_reason,'left_alone');
 assert.equal(last.stt_fault.kinds[0].detail,'zoom-sdk: permission_timeout');
});

test('a refused credential, and every missing part, is a join failure and never a browser',async t=>{
 for(const [options,code] of [
  [{files:['refuse-auth']},'authentication_failed (code 3)'],
  [{secretFile:false},'credentials_missing'],
  [{env:{ZOOM_CLIENT_SECRET_FILE:'/nonexistent/secret'}},'credentials_unreadable'],
  [{env:{ZOOM_CLIENT_SECRET:SECRET}},'credentials_ambiguous'],
  [{env:{ZOOM_SDK_DIR:'/nonexistent'}},'runtime_missing'],
  [{inv:{meetingUrl:'https://zoom.us/my/someone',nativeMeetingId:'someone'}},'meeting_id_unsupported'],
 ]){
  const bot=await start(t,options);const last=await bot.reached('failed');
  assert.equal(last.reason,`zoom-sdk: ${code}`);assert.equal(last.completion_reason,'join_failure');
  assert.equal((await bot.exited).code,1);bot.noSecrets();
 }
});

test('meeting id: the native id, or the one in the link',()=>{
 assert.equal(meetingIdOf({nativeMeetingId:'123 4567 8901'}),'12345678901');
 for(const link of ['https://zoom.us/j/123456789?pwd=x','https://acme.zoom.us/w/123456789','https://app.zoom.us/wc/join/123456789','https://app.zoom.us/wc/123456789/join'])assert.equal(meetingIdOf({meetingUrl:link}),'123456789');
 assert.throws(()=>meetingIdOf({meetingUrl:null}),{code:'meeting_id_unsupported'});
});

test('the JWT carries the claims the SDK asks for, for longer than a capped meeting',()=>{
 const now=1_700_000_000_000,credentials=readCredentials({ZOOM_CLIENT_ID:CLIENT,ZOOM_CLIENT_SECRET:SECRET});
 const [head,claims]=signMeetingJwt(credentials,now).split('.').map(p=>{try{return JSON.parse(Buffer.from(p,'base64url'));}catch{return undefined;}});
 assert.deepEqual(head,{alg:'HS256',typ:'JWT'});
 assert.equal(claims.appKey,CLIENT);assert.equal(claims.exp,claims.tokenExp);
 assert.ok(claims.exp-claims.iat>4*3600&&claims.exp-claims.iat<=48*3600&&claims.iat*1000<=now);
});
