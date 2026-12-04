// SIM-03 deterministic design comparison; no application runtime.
const designs=[{"id":"A","name":"Direct trigger and mutable last-run summary"},{"id":"B","name":"Durable fire record with separate command admission"},{"id":"C","name":"Transactional occurrence-to-command admission and authoritative projection"}];
function request(overrides={}){return {tenant:"t1",job:"j1",kind:"scheduled",slot:"2026-12-04T12:00:00Z",requestId:"manual-1",actor:"creator",authorized:true,agentTenant:"t1",revision:1,payload:"read-only-goal",paid:false,...overrides};}
class Scheduler {
 constructor(d){this.d=d;this.jobs={"t1:j1":{active:true,revision:1,creator:"creator",count:0,max:3,deleted:false},"t2:j1":{active:true,revision:1,creator:"creator2",count:0,max:3,deleted:false}};this.fires=[];this.commands=[];this.events=[];this.trace=[];this.seq=0;this.summary={};this.missed=[];}
 snap(){return JSON.parse(JSON.stringify({jobs:this.jobs,fires:this.fires,commands:this.commands,events:this.events,summary:this.summary,missed:this.missed}));}
 scope(r){return `${r.tenant}:${r.job}`;}
 identity(r){return JSON.stringify([r.tenant,r.job,r.kind,r.kind==="manual"?[r.actor,r.requestId]:r.slot]);}
 note(action,detail){this.trace.push({action,detail});}
 get(r){return this.jobs[this.scope(r)];}
 submit(r,fault="none"){const job=this.get(r),key=this.identity(r);
  if(!job||job.deleted||!job.active||job.count>=job.max)return {status:"skipped",id:null};
  if(this.d==="C"&&(!r.authorized||r.agentTenant!==r.tenant||r.paid||r.revision!==job.revision||(r.kind==="manual"?!r.requestId:!r.slot)||(r.kind==="scheduled"&&r.actor!==job.creator)))return {status:"denied",id:null};
  if(this.d!=="A"){const old=this.fires.find(f=>f.key===key);if(old)return old.payload===r.payload&&old.revision===r.revision?{status:"existing",id:old.commandId}:{status:"conflict",id:null};}
  if(fault==="db_down")return {status:"unavailable",id:null};
  if(this.d==="C"&&["command_write","event_write","crash_between"].includes(fault))return {status:"unavailable",id:null};
  const id=`c${++this.seq}`,fire={key,scope:this.scope(r),seq:job.count+1,commandId:id,payload:r.payload,revision:r.revision,actor:r.actor,status:"admitted"};
  job.count++;
  if(this.d!=="A")this.fires.push(fire);
  this.summary[fire.scope]={seq:fire.seq,commandId:id,status:this.d==="A"?"running":"queued"};
  if(fault==="command_write"||fault==="crash_between")return {status:"unavailable",id:null};
  if(this.d!=="A")this.commands.push({id,tenant:r.tenant,state:"queued",version:0,artifact:false});
  if(fault==="event_write")return {status:"unavailable",id:null};
  this.events.push({type:"admitted",id,key});
  this.note("submit",fire);
  return {status:fault==="lost_ack"?"unavailable":"accepted",id:fault==="lost_ack"?null:id};
 }
 project(id,state,version=1,artifact=false){const c=this.commands.find(x=>x.id===id),f=this.fires.find(x=>x.commandId===id);
  if(this.d==="A"){const s=Object.values(this.summary).find(x=>x.commandId===id);if(s)s.status="success";return true;}
  if(!c||!f)return false;
  if(this.d==="C"&&(version<=c.version||["succeeded","failed","cancelled"].includes(c.state)||!["queued","claimed","executing","awaiting_external","reconciliation_required","succeeded","failed","cancelled"].includes(state)||(state==="succeeded"&&!artifact)))return false;
  c.state=state;c.version=version;c.artifact=artifact;
  const s=this.summary[f.scope];if(this.d==="B"||s.seq===f.seq)this.summary[f.scope]={seq:f.seq,commandId:id,status:state};
  this.note("projection",{id,state,version});return true;
 }
 returned(id,outcome){if(this.d==="C")return false;if(this.d==="A")return this.project(id,"succeeded");return this.project(id,outcome==="SUCCESS"?"succeeded":"failed");}
 pause(r){this.get(r).active=false;}
 resume(r){this.get(r).active=true;}
 revise(r){this.get(r).revision++;}
 remove(r){const j=this.get(r);j.deleted=true;j.active=false;if(this.d!=="C"){this.fires=this.fires.filter(f=>f.scope!==this.scope(r));}}
 catchup(r,slots,limit){if(this.d!=="C"){for(const slot of slots)this.submit({...r,slot});return;}for(const slot of slots.slice(0,limit))this.submit({...r,slot});for(const slot of slots.slice(limit))this.missed.push({scope:this.scope(r),slot,reason:"catchup_limit"});}
}
const cases=[["P01","admission","Stable durable command before accepted response",m=>{const r=m.submit(request());return r.status==="accepted"&&m.commands.some(c=>c.id===r.id)&&m.fires.length===1;}],
["P02","identity","Duplicate scheduled occurrence returns same command",m=>{const a=m.submit(request()),b=m.submit(request());return a.id===b.id&&m.get(request()).count===1;}],
["P03","identity","Distinct scheduled occurrences create distinct commands",m=>{const a=m.submit(request()),b=m.submit(request({slot:"next"}));return a.id!==b.id&&m.commands.length===2;}],
["P04","identity","Manual retry is idempotent",m=>{const r=request({kind:"manual"});return m.submit(r).id===m.submit(r).id&&m.get(r).count===1;}],
["P05","identity","Manual and scheduled occurrences cannot collide",m=>{const a=m.submit(request()),b=m.submit(request({kind:"manual"}));return a.id!==b.id&&m.fires.length===2;}],
["P06","identity","Same occurrence changed payload conflicts",m=>{m.submit(request());return m.submit(request({payload:"changed"})).status==="conflict";}],
["P07","identity","Tenant namespaces independent",m=>{const a=m.submit(request()),b=m.submit(request({tenant:"t2",agentTenant:"t2",actor:"creator2"}));return a.id!==b.id&&m.fires.length===2;}],
["P08","authority","Unqualified principal denied",m=>m.submit(request({authorized:false})).status==="denied"&&m.get(request()).count===0],
["P09","authority","Cross-tenant agent denied",m=>m.submit(request({agentTenant:"t2"})).status==="denied"],
["P10","authority","Scheduled creator impersonation denied",m=>m.submit(request({actor:"spoof"})).status==="denied"],
["P11","authority","Paid execution excluded",m=>m.submit(request({paid:true})).status==="denied"],
["P12","authority","Stale configuration revision denied",m=>{m.revise(request());return m.submit(request()).status==="denied";}],
["P13","authority","Missing occurrence identity denied",m=>m.submit(request({slot:""})).status==="denied"],
["P14","limits","Paused schedule cannot admit new fire",m=>{m.pause(request());return m.submit(request()).status==="skipped"&&m.get(request()).count===0;}],
["P15","limits","Max admitted runs enforced",m=>{m.get(request()).max=1;m.submit(request());return m.submit(request({slot:"next"})).status==="skipped"&&m.get(request()).count===1;}],
["P16","limits","Duplicate does not consume second run",m=>{m.get(request()).max=2;m.submit(request());m.submit(request());return m.get(request()).count===1&&m.submit(request({slot:"next"})).status==="accepted";}],
["P17","atomicity","Database down leaves no accepted work",m=>m.submit(request(),"db_down").status==="unavailable"&&m.get(request()).count===0],
["P18","atomicity","Command write failure rolls back fire and cap",m=>{m.submit(request(),"command_write");return m.get(request()).count===0&&m.fires.length===0&&m.commands.length===0;}],
["P19","atomicity","Event failure rolls back command and fire",m=>{m.submit(request(),"event_write");return m.get(request()).count===0&&m.fires.length===0&&m.commands.length===0;}],
["P20","atomicity","Interruption between writes leaves no partial admission",m=>{m.submit(request(),"crash_between");return m.get(request()).count===0&&m.fires.length===0;}],
["P21","recovery","Lost acknowledgement recovers same committed command",m=>{m.submit(request(),"lost_ack");const r=m.submit(request());return r.status==="existing"&&m.get(request()).count===1&&m.commands.length===1;}],
["P22","outcome","Raw REJECTED cannot declare success",m=>{const a=m.submit(request());m.returned(a.id,"REJECTED");return m.summary["t1:j1"].status!=="success"&&m.summary["t1:j1"].status!=="succeeded";}],
["P23","outcome","Raw SUCCESS cannot replace durable acceptance",m=>{const a=m.submit(request());m.returned(a.id,"SUCCESS");return m.summary["t1:j1"].status==="queued";}],
["P24","outcome","Authoritative accepted success projects success",m=>{const a=m.submit(request());return m.project(a.id,"succeeded",1,true)&&m.summary["t1:j1"].status==="succeeded";}],
["P25","outcome","Unknown result retains explicit reconciliation state",m=>{const a=m.submit(request());return m.project(a.id,"reconciliation_required",1)&&m.summary["t1:j1"].status==="reconciliation_required";}],
["P26","outcome","Stale event cannot overwrite latest version",m=>{const a=m.submit(request());m.project(a.id,"executing",2);return !m.project(a.id,"queued",1)&&m.summary["t1:j1"].status==="executing";}],
["P27","outcome","Older fire completion cannot replace latest fire projection",m=>{const a=m.submit(request()),b=m.submit(request({slot:"next"}));m.project(a.id,"succeeded",1,true);return m.summary["t1:j1"].commandId===b.id;}],
["P28","retention","Schedule deletion preserves admitted fire evidence",m=>{const a=m.submit(request());m.remove(request());return m.fires.some(f=>f.commandId===a.id)&&m.commands.some(c=>c.id===a.id);}],
["P29","recovery","Bounded catchup preserves explicit omitted occurrences",m=>{m.catchup(request(),["s1","s2","s3"],2);return m.get(request()).count===2&&m.missed.length===1&&m.missed[0].slot==="s3";}],
["P30","outcome","Terminal projection cannot regress",m=>{const a=m.submit(request());m.project(a.id,"succeeded",1,true);return !m.project(a.id,"executing",2)&&m.summary["t1:j1"].status==="succeeded";}]];
function run(){const results=[];for(const [scenario_id,group,expected,test] of cases)for(const design of designs){const m=new Scheduler(design.id);let passed=false,error=null;try{passed=test(m)===true;}catch(e){error=String(e);}results.push({scenario_id,design_id:design.id,group,expected,observed:m.snap(),passed,error,trace:m.trace});}return results;}
const results=run();
const scores=designs.map(d=>({id:d.id,passed:results.filter(r=>r.design_id===d.id&&r.passed).length,failed:results.filter(r=>r.design_id===d.id&&!r.passed).map(r=>r.scenario_id)}));
const receipt={"schema_version":"1.0.0","section_id":"SIM-03","source_sha":"bd0943c5eefc2baafbdcfa93f9ec358da3ee2e6c","authority_sha":"01cd7f2f4a344b952b9243884c9b827680b00460","parent_qualification":"017f99f0f227114023d76e59eed72a97d99c1cf7","evidence_class":"source_model","prebuild":[{"id":"PRE-01","facts":["Scheduler owns configuration and fires; source calls executor directly","Manual trigger route returns running message regardless actual result","Schedule update route writes through private session factory"],"decision":"Scheduler owns occurrence, canonical admission owns command, execution repository owns outcomes","unknown":["Actual permission scope and complete caller closure"]},{"id":"PRE-02","facts":["ScheduledJob persists configuration and last-run summary; no occurrence ledger in reviewed model","Callback receives job_id only; run_count increment before mission ID","SIM-01/02 scoped qualification inherited"],"decision":"Stable tenant/job/occurrence identity, immutable configuration snapshot, transactional common admission; project latest admitted fire by sequence","unknown":["APScheduler exact occurrence delivery adapter, production transaction integration"]},{"id":"PRE-03","facts":["Nonraising executor results mark success; event append failure swallowed","Reload re-registers active jobs; interval reconstruction lacks explicit persisted anchor in reviewed registration"],"decision":"Explicit catch-up decisions, durable occurrence identity, authorization revalidation, atomic cap and admission, monotonic authoritative projection","unknown":["Actual concurrent firing, clock/zone edge cases, downtime policy, provider and treasury behavior"]}],"designs":[{"id":"A","name":"Direct trigger and mutable last-run summary"},{"id":"B","name":"Durable fire record with separate command admission"},{"id":"C","name":"Transactional occurrence-to-command admission and authoritative projection"}],"scenarios":[{"id":"P01","group":"admission","expected":"Stable durable command before accepted response"},{"id":"P02","group":"identity","expected":"Duplicate scheduled occurrence returns same command"},{"id":"P03","group":"identity","expected":"Distinct scheduled occurrences create distinct commands"},{"id":"P04","group":"identity","expected":"Manual retry is idempotent"},{"id":"P05","group":"identity","expected":"Manual and scheduled occurrences cannot collide"},{"id":"P06","group":"identity","expected":"Same occurrence changed payload conflicts"},{"id":"P07","group":"identity","expected":"Tenant namespaces independent"},{"id":"P08","group":"authority","expected":"Unqualified principal denied"},{"id":"P09","group":"authority","expected":"Cross-tenant agent denied"},{"id":"P10","group":"authority","expected":"Scheduled creator impersonation denied"},{"id":"P11","group":"authority","expected":"Paid execution excluded"},{"id":"P12","group":"authority","expected":"Stale configuration revision denied"},{"id":"P13","group":"authority","expected":"Missing occurrence identity denied"},{"id":"P14","group":"limits","expected":"Paused schedule cannot admit new fire"},{"id":"P15","group":"limits","expected":"Max admitted runs enforced"},{"id":"P16","group":"limits","expected":"Duplicate does not consume second run"},{"id":"P17","group":"atomicity","expected":"Database down leaves no accepted work"},{"id":"P18","group":"atomicity","expected":"Command write failure rolls back fire and cap"},{"id":"P19","group":"atomicity","expected":"Event failure rolls back command and fire"},{"id":"P20","group":"atomicity","expected":"Interruption between writes leaves no partial admission"},{"id":"P21","group":"recovery","expected":"Lost acknowledgement recovers same committed command"},{"id":"P22","group":"outcome","expected":"Raw REJECTED cannot declare success"},{"id":"P23","group":"outcome","expected":"Raw SUCCESS cannot replace durable acceptance"},{"id":"P24","group":"outcome","expected":"Authoritative accepted success projects success"},{"id":"P25","group":"outcome","expected":"Unknown result retains explicit reconciliation state"},{"id":"P26","group":"outcome","expected":"Stale event cannot overwrite latest version"},{"id":"P27","group":"outcome","expected":"Older fire completion cannot replace latest fire projection"},{"id":"P28","group":"retention","expected":"Schedule deletion preserves admitted fire evidence"},{"id":"P29","group":"recovery","expected":"Bounded catchup preserves explicit omitted occurrences"},{"id":"P30","group":"outcome","expected":"Terminal projection cannot regress"}],"limitations":["Hypothetical models, not actual scheduler or database execution","Sequential operations model contention but do not prove locking","Occurrence slot and manual request identity supplied as trusted fixture; canonical UTC and schedule generation not proved","Candidate lookup occurs after active/cap checks; lost acknowledgement at cap or after pause may fail readback","Authorization uses synthetic booleans and actor strings; payload digest and actual policy binding unproved","Catch-up policy provisional, no actual APScheduler restart or cron/DST evaluation","Projection accepts synthetic authoritative snapshots; receipt binding and actual outbox delivery unproved","No paid effects; complete transition lifecycle inherited open"],"decision":{"status":"UNVERIFIED","selected":"C","reason":"Best modeled fit; challenge and real qualification required"}};
receipt.results=results;receipt.scores=scores;
console.log(JSON.stringify(receipt,null,2));
