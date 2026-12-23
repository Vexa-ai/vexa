/** Native SDK join and capture behind the bot's own seam (src/wiring/meeting-backend.ts).
 *
 * It joins, reports the bot's statuses and hands over each participant's audio. The lane, STT,
 * transcript sink, lifecycle events and stop belong to the bot. Every reason it returns is a fixed
 * code, plus the SDK's integer result where there is one: no credential, token or meeting address. */
import {createSdkJoinSession} from '@vexa/join/node';
import {createSdkCapture} from '@vexa/zoom-sdk-capture';
import {createJoinTimer} from '../../dist/join/driver.js';
import {createNativeMeetingRuntime} from './session.mjs';
import {readCredentials,signMeetingJwt} from './credentials.mjs';

export const BACKEND_NAME='zoom-sdk';
/** From the start of the subprocess to a waiting room, a waiting host or the meeting. */
export const CONNECT_TIMEOUT_MS=60000;
export const DEFAULT_LOBBY_TIMEOUT_MS=300000;
/** Together inside the orchestrator's 8 s bound on leaving. */
const LEAVE_TIMEOUT_MS=4000,CLEANUP_TIMEOUT_MS=2000;
/** The capture's silence watchdog off (the longest timer Node takes): a quiet room is not a fault,
 * and the bot's own silence window ends an empty meeting. */
const NO_WATCHDOG_MS=2**31-1;
const fault=code=>Object.assign(new Error(code),{code});
const WAITING=new Set(['waiting_for_host','waiting_room']);

/** The numeric meeting id: the invocation's own, or the one in a /j/, /w/ or /wc/ link. */
export function meetingIdOf(inv){
 const native=(inv.nativeMeetingId??'').replace(/[\s-]/g,'');
 if(/^[0-9]{9,11}$/.test(native))return native;
 let path='';try{path=new URL(inv.meetingUrl).pathname;}catch{}
 const found=/^\/(?:j|w|wc|wc\/join)\/([0-9]{9,11})(?:\/|$)/.exec(path);
 if(!found)throw fault('meeting_id_unsupported');
 return found[1];
}

export function createNativeBackend(inv,{env=process.env,connectTimeoutMs=CONNECT_TIMEOUT_MS,log=m=>console.log(m)}={}){
 const lobbyBudgetMs=inv.automaticLeave?.waitingRoomTimeout||DEFAULT_LOBBY_TIMEOUT_MS;
 let runtime,session,lastSignals,removed=false,notifyRemoval=()=>{};
 const abort=new AbortController(),identities=new Map();
 /** Leave (when there is anything to leave), then end the subprocess. */
 const shutdown=async()=>{
  try{await session?.leave();}catch{log(`[bot] ${BACKEND_NAME}: departure was not confirmed`);}
  await runtime?.dispose();
 };
 const join={
  async join(report){
   const timer=createJoinTimer();
   let waiting=false,waitingRoom=false,expired,failure,phase;
   const verdict=(outcome,code,nativeCode)=>{
    const reason=`${BACKEND_NAME}: ${code}${Number.isInteger(nativeCode)?` (code ${nativeCode})`:''}`;
    lastSignals=timer.signals({lobbyBudgetMs,detail:reason});
    return {outcome,reason,signals:lastSignals};
   };
   const arm=(ms,code)=>{clearTimeout(phase);phase=setTimeout(()=>{expired=code;abort.abort();},ms);};
   try{
    const jwt=signMeetingJwt(readCredentials(env));
    const config={meetingId:meetingIdOf(inv),displayName:inv.botName.slice(0,128),jwt,...(inv.passcode?{password:inv.passcode}:{})};
    runtime=createNativeMeetingRuntime({sdkDir:env.ZOOM_SDK_DIR,addonPath:env.ZOOM_SDK_ADDON,leaveTimeoutMs:LEAVE_TIMEOUT_MS,cleanupTimeoutMs:CLEANUP_TIMEOUT_MS});
    arm(connectTimeoutMs,'connect_timeout');
    session=createSdkJoinSession(runtime,config,{
     signal:abort.signal,
     timeoutMs:connectTimeoutMs+2*lobbyBudgetMs+1000,      // past every phase deadline above
     onState(event){
      if(event.kind==='failure'){failure??=event;return;}
      log(`[bot] ${BACKEND_NAME}: ${event.state}`);
      if(!WAITING.has(event.state))return;
      if(!waiting){waiting=true;timer.markLobby();lastSignals=timer.signals({lobbyBudgetMs});void report('awaiting_admission');arm(lobbyBudgetMs,'admission_timeout');}
      // The host has started the meeting: the budget for being let in counts from here.
      if(event.state==='waiting_room'&&!waitingRoom){waitingRoom=true;arm(lobbyBudgetMs,'admission_timeout');}
     },
    });
    // Before admission resolves, so a removal in the same breath is not missed.
    session.onRemoval(()=>{if(removed)return;removed=true;notifyRemoval();});
    await session.admitted;
    lastSignals=timer.signals({lobbyBudgetMs});
    return {outcome:'admitted',signals:lastSignals};
   }catch(error){
    const code=expired??error.code??'native_error';
    const result=expired==='admission_timeout'?verdict('timeout',code)
     // Out of the waiting room without admission: the host refused, or ended the meeting. The SDK's
     // own code, when it sent one, rides along.
     :waitingRoom&&(code==='join_failed'||code==='ended_before_admission')?verdict('rejected',code,failure?.nativeCode)
     :verdict('error',code,failure?.nativeCode);
    await shutdown();
    return result;
   }finally{clearTimeout(phase);}
  },
  onRemoval(callback){
   let watching=true;notifyRemoval=()=>{if(watching)callback();};
   if(removed)queueMicrotask(notifyRemoval);
   return ()=>{watching=false;};
  },
  leave:shutdown,
  async withdraw(){abort.abort();await shutdown();},
  lastSignals:()=>lastSignals,
 };
 return {
  name:BACKEND_NAME,join,
  channelKey:channel=>identities.get(channel)??`sdk-ch-${channel}`,
  async startCapture({audio,fault:onFault}){
   let failed=false;
   const failOnce=code=>{if(failed||removed)return;failed=true;onFault(code);};
   const capture=createSdkCapture(runtime,{
    audioChunk(frame){identities.set(frame.speakerIndex,frame.speakerId);audio(frame.speakerIndex,frame.speakerName,frame.samples,frame.ts);},
    event(){},finalize(){},
   },{mode:'per-participant',noAudioMs:NO_WATCHDOG_MS,onError:failOnce,onState:state=>log(`[bot] ${BACKEND_NAME}: capture ${state}`)});
   // Not awaited: the host may take a while to allow recording, and removal is watched meanwhile.
   capture.start().catch(error=>failOnce(error.code??'capture_start_failed'));
   return ()=>capture.stop();
  },
 };
}
