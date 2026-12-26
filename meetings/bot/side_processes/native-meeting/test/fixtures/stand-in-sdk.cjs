// A stand-in for the operator's compiled addon: the same class, callbacks and call order the worker
// uses, with no Zoom code in it. The test drives it by creating files next to it:
//   waiting-room, admit, refuse, end, refuse-auth, deny-recording   (what the host or Zoom does)
// and reads back what it was given from joined.json, jwt, left and cleaned.
const fs=require('node:fs'),path=require('node:path');
const at=name=>path.join(__dirname,name),has=name=>fs.existsSync(at(name));
const PEOPLE=[{id:41,name:'Ada',level:9000},{id:57,name:'Grace',level:-9000}];
module.exports.ZoomSDK=class {
 onAuthResult(f){this.auth=f;} onMeetingStatus(f){this.status=f;} onOneWayAudioData(f){this.audio=f;}
 initialize(){}
 authenticate({jwt}){fs.writeFileSync(at('jwt'),jwt);setTimeout(()=>this.auth(has('refuse-auth')?{success:false,code:3}:{success:true}),5);}
 joinMeeting(config){
  fs.writeFileSync(at('joined.json'),JSON.stringify(config));
  let state='connecting';const go=(next,code)=>{state=next;this.status({status:next,...(code===undefined?{}:{code})});};
  this.poll=setInterval(()=>{
   if(state==='connecting'&&has('waiting-room'))go('waiting_room');
   else if(state==='waiting_room'&&has('refuse')){clearInterval(this.poll);go('failed',7);}
   else if(state!=='in_meeting'&&has('admit'))go('in_meeting');
   else if(state==='in_meeting'&&has('end')){clearInterval(this.poll);this.stopRecording();go('ended');}
  },10);
 }
 joinAudio(){}
 getUserInfo(id){const person=PEOPLE.find(p=>p.id===id);return {userName:person.name,isSelf:false};}
 startRecording(){
  if(has('deny-recording'))throw Error('SDKERR_NO_PERMISSION');
  // Both people talk at once, 20 ms of 32 kHz mono each, as the SDK's one-way callback delivers it.
  const frame=level=>{const pcm=Buffer.alloc(1280);for(let i=0;i<pcm.length;i+=2)pcm.writeInt16LE(level,i);return pcm;};
  this.talk=setInterval(()=>{for(const p of PEOPLE)this.audio(frame(p.level),32000,p.id,Date.now(),1);},20);
 }
 stopRecording(){clearInterval(this.talk);}
 leaveMeeting(){clearInterval(this.poll);fs.writeFileSync(at('left'),'yes');this.status({status:'ended'});}
 cleanup(){fs.writeFileSync(at('cleaned'),'yes');}
};
