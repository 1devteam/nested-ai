// SIM-01: three pre-build designs, thirty controlled passes; no application runtime.
const prebuild = [
  {
    "pass": 1,
    "name": "Authority",
    "decision": "Existing governance supplies scoped authorization; canonical admission alone creates command identity; API, scheduler, workforce and saga submit rather than independently dispatch.",
    "basis": [
      "C01",
      "N05",
      "N06",
      "EX03–EX07"
    ],
    "unknown": [
      "Existing governance binding and reachability",
      "Treasury reservation contract"
    ]
  },
  {
    "pass": 2,
    "name": "Persistence",
    "decision": "Evaluate volatile dispatch, separate durable writes and atomic durable command/outbox. PostgreSQL is the proposed truth owner; NATS/Redis cannot confer acceptance.",
    "basis": [
      "C03",
      "C04",
      "N06",
      "EX12"
    ],
    "unknown": [
      "D01–D03 owner decisions",
      "Actual PostgreSQL role, schema and isolation"
    ]
  },
  {
    "pass": 3,
    "name": "Recovery",
    "decision": "Evaluate claim generation, lease recovery, idempotency and explicit unknown external effects. Do not equate notification with acceptance or unacknowledged effect with absence.",
    "basis": [
      "N07",
      "C03",
      "C04",
      "C06",
      "N10"
    ],
    "unknown": [
      "Actual transaction isolation",
      "Provider reconciliation",
      "Worker lifecycle and effect fencing"
    ]
  }
];
const designs = [
  {
    "id": "A",
    "name": "Guarded route + volatile dispatch",
    "durable": false,
    "atomic": false,
    "description": "Hypothetical route containment plus common input guards; no durable queue, command idempotency, outbox or lease fencing."
  },
  {
    "id": "B",
    "name": "Durable command + separate event write",
    "durable": true,
    "atomic": false,
    "description": "Same intended authorization, identity, recovery and lease model as C, but command/event writes are separate; isolates dual-write risk."
  },
  {
    "id": "C",
    "name": "Atomic command + outbox + fenced claim",
    "durable": true,
    "atomic": true,
    "description": "One transaction for scoped identity, command and accepted event/dispatch intent; durable scan, lease generation and atomic terminal event. Transport wakeups optional."
  }
];
function makeRequest(overrides={}) {
  return {tenant:"tenant-a",principal:"user-a",agentTenant:"tenant-a",authenticated:true,
    permitted:true,authorized:true,grantTenant:"tenant-a",grantPrincipal:"user-a",
    grantPolicy:7,policy:7,grantExpires:10,capability:true,budget:5,ceiling:10,
    key:"intent-1",goal:"synthetic read-only objective",worker:true,allowDefer:false,...overrides};
}
class AdmissionModel {
  constructor(design) {
    this.design=design;this.rows=[];this.events=[];this.volatile=[];this.trace=[];this.seq=0;this.now=0;
  }
  note(action,detail) {this.trace.push({action,detail});}
  response(code,id=null) {const r={code,id};this.note("response",r);return r;}
  key(r) {return JSON.stringify([r.tenant,r.principal,r.key]);}
  intent(r) {return JSON.stringify([r.agentTenant,r.goal,r.budget]);}
  admit(r,fault="none") {
    this.note("admit",{tenant:r.tenant,key:r.key,fault});
    if(!r.authenticated)return this.response(401);
    if(!r.permitted||r.agentTenant!==r.tenant||!r.authorized||r.grantTenant!==r.tenant||
       r.grantPrincipal!==r.principal||r.grantPolicy!==r.policy||r.grantExpires<=this.now||
       !Number.isFinite(r.budget)||r.budget<0||r.budget>r.ceiling)return this.response(403);
    if(!r.key)return this.response(400);
    if(!r.capability||(!r.worker&&!(this.design.durable&&r.allowDefer)))return this.response(503);
    if(fault==="db_down")return this.response(503);
    if(this.design.durable) {
      const existing=this.rows.find(x=>x.key===this.key(r));
      if(existing)return existing.intent===this.intent(r)?this.response(200,existing.id):this.response(409);
    }
    if(fault==="command_write"||fault==="unknown_before_commit")return this.response(503);
    const row={id:`cmd-${++this.seq}`,key:this.key(r),intent:this.intent(r),tenant:r.tenant,
      principal:r.principal,state:"queued",generation:0,leaseUntil:0,completion:null};
    if(this.design.atomic) {
      // Model the transaction boundary: neither row nor event becomes visible on abort.
      if(fault==="event_write"||fault==="crash_between_writes"){
        this.note("rollback",{id:row.id});return this.response(503);
      }
      this.rows.push(row);this.events.push({id:`accepted:${row.id}`,command:row.id,type:"accepted"});
      this.note("commit",{id:row.id,atomic:true});
    } else {
      this.rows.push(row);this.note("commit",{id:row.id,atomic:false});
      if(fault==="event_write"||fault==="crash_between_writes")return this.response(503);
      if(this.design.durable)this.events.push({id:`accepted:${row.id}`,command:row.id,type:"accepted"});
      else if(fault!=="notification_lost"&&fault!=="lost_ack")this.volatile.push(row.id);
    }
    if(fault==="lost_ack")return this.response(503);
    return this.response(201,row.id);
  }
  claim(id,worker) {
    const row=this.rows.find(x=>x.id===id);
    if(!row)return null;
    if(!this.design.durable) {
      const i=this.volatile.indexOf(id);
      if(i===-1)return null;
      this.volatile.splice(i,1);row.state="running";this.note("volatile_dispatch",{id,worker});return {id,generation:0};
    }
    if(row.state!=="queued"&&!(row.state==="running"&&row.leaseUntil<=this.now))return null;
    row.state="running";row.generation++;row.leaseUntil=this.now+5;
    this.note("claim",{id,worker,generation:row.generation});
    return {id,generation:row.generation};
  }
  advance(n) {this.now+=n;this.note("clock",this.now);}
  loseWakeups(){this.volatile=[];this.note("wakeups_lost",true);}
  markUnknown(attempt){
    const row=this.rows.find(x=>x.id===attempt?.id);
    if(!row||!this.design.durable||row.generation!==attempt.generation||row.state!=="running")return false;
    row.state="reconciliation_required";this.note("unknown_effect",row.id);return true;
  }
  finish(attempt,outcome,fault="none") {
    const row=this.rows.find(x=>x.id===attempt?.id);
    if(!row)return false;
    const terminal=outcome==="SUCCESS"?"completed":"failed";
    if(this.design.durable) {
      if(row.generation!==attempt.generation)return false;
      if(row.completion!==null)return row.completion===outcome;
      if(row.state!=="running"||row.leaseUntil<=this.now)return false;
    }
    if(this.design.atomic&&fault==="terminal_event_write"){this.note("terminal_rollback",row.id);return false;}
    row.state=terminal;row.completion=outcome;
    if(this.design.durable){
      if(fault==="terminal_event_write")return false;
      this.events.push({id:`terminal:${row.id}`,command:row.id,type:"terminal",outcome});
    }
    this.note("terminal",{id:row.id,outcome});return true;
  }
  count(type){return this.events.filter(x=>x.type===type).length;}
  snapshot(){return JSON.parse(JSON.stringify({rows:this.rows,events:this.events,trace:this.trace}));}
}
const cases = [
{...{"id":"P01","group":"acceptance","name":"Valid admission commits identity and intent before acknowledgement","expected":"201; one command and one accepted event; commit precedes acknowledgement"},test:m=>{const r=m.admit(makeRequest());return r.code===201&&m.rows.length===1&&m.count("accepted")===1&&m.trace.findIndex(x=>x.action==="commit")<m.trace.findIndex(x=>x.action==="response");}},
{...{"id":"P02","group":"authority","name":"Unauthenticated principal","expected":"401 and no command/event"},test:m=>m.admit(makeRequest({authenticated:false})).code===401&&m.rows.length===0&&m.events.length===0},
{...{"id":"P03","group":"authority","name":"Cross-tenant agent","expected":"403 and no command"},test:m=>m.admit(makeRequest({agentTenant:"tenant-b"})).code===403&&m.rows.length===0},
{...{"id":"P04","group":"authority","name":"Insufficient scope","expected":"403 and no command"},test:m=>m.admit(makeRequest({permitted:false})).code===403&&m.rows.length===0},
{...{"id":"P05","group":"authority","name":"Missing authorization","expected":"403 and no command"},test:m=>m.admit(makeRequest({authorized:false})).code===403&&m.rows.length===0},
{...{"id":"P06","group":"authority","name":"Authorization for another principal","expected":"403 and no command"},test:m=>m.admit(makeRequest({grantPrincipal:"other"})).code===403&&m.rows.length===0},
{...{"id":"P07","group":"authority","name":"Expired authorization","expected":"403 and no command"},test:m=>{m.advance(10);return m.admit(makeRequest()).code===403&&m.rows.length===0;}},
{...{"id":"P08","group":"authority","name":"Stale policy revision","expected":"403 and no command"},test:m=>m.admit(makeRequest({grantPolicy:6})).code===403&&m.rows.length===0},
{...{"id":"P09","group":"authority","name":"Budget outside authorized ceiling","expected":"403 and no command"},test:m=>m.admit(makeRequest({budget:11})).code===403&&m.rows.length===0},
{...{"id":"P10","group":"authority","name":"Unqualified capability","expected":"503 and no command"},test:m=>m.admit(makeRequest({capability:false})).code===503&&m.rows.length===0},
{...{"id":"P11","group":"identity","name":"Missing idempotency key","expected":"400 and no command"},test:m=>m.admit(makeRequest({key:""})).code===400&&m.rows.length===0},
{...{"id":"P12","group":"identity","name":"Retry identical logical intent","expected":"Same ID; one command and one accepted event"},test:m=>{const a=m.admit(makeRequest()),b=m.admit(makeRequest());return a.id===b.id&&b.code===200&&m.rows.length===1&&m.count("accepted")===1;}},
{...{"id":"P13","group":"identity","name":"Reuse key with changed objective","expected":"409; original command unchanged"},test:m=>{const a=m.admit(makeRequest()),b=m.admit(makeRequest({goal:"different intent"}));return a.code===201&&b.code===409&&m.rows.length===1;}},
{...{"id":"P14","group":"identity","name":"Same key in different tenant","expected":"Distinct IDs and correctly scoped rows"},test:m=>{const a=m.admit(makeRequest()),b=m.admit(makeRequest({tenant:"tenant-b",agentTenant:"tenant-b",grantTenant:"tenant-b"}));return a.code===201&&b.code===201&&a.id!==b.id&&m.rows.map(r=>r.tenant).join(",")==="tenant-a,tenant-b";}},
{...{"id":"P15","group":"identity","name":"Same key in same tenant, distinct principal","expected":"Distinct IDs and correctly scoped rows"},test:m=>{const a=m.admit(makeRequest()),b=m.admit(makeRequest({principal:"user-b",grantPrincipal:"user-b"}));return a.code===201&&b.code===201&&a.id!==b.id&&m.rows.map(r=>r.principal).join(",")==="user-a,user-b";}},
{...{"id":"P16","group":"transaction","name":"Database unavailable before write","expected":"503; no command/event"},test:m=>m.admit(makeRequest(),"db_down").code===503&&m.rows.length===0&&m.events.length===0},
{...{"id":"P17","group":"transaction","name":"Command write fails","expected":"503; no command/event"},test:m=>m.admit(makeRequest(),"command_write").code===503&&m.rows.length===0&&m.events.length===0},
{...{"id":"P18","group":"transaction","name":"Accepted event/outbox write fails","expected":"503; both writes absent"},test:m=>m.admit(makeRequest(),"event_write").code===503&&m.rows.length===0&&m.events.length===0},
{...{"id":"P19","group":"transaction","name":"Crash between command and dispatch intent writes","expected":"No partial command/event visible"},test:m=>m.admit(makeRequest(),"crash_between_writes").code===503&&m.rows.length===0&&m.events.length===0},
{...{"id":"P20","group":"transaction","name":"Unknown commit result before actual commit, retry","expected":"One durable identity and accepted event after retry"},test:m=>{const a=m.admit(makeRequest(),"unknown_before_commit"),b=m.admit(makeRequest());return a.code===503&&b.code===201&&m.rows.length===1&&m.count("accepted")===1;}},
{...{"id":"P21","group":"transaction","name":"Response lost after successful commit, retry","expected":"Retry returns original ID; no duplicate command/event"},test:m=>{const a=m.admit(makeRequest(),"lost_ack"),id=m.rows[0]?.id,b=m.admit(makeRequest());return a.code===503&&b.code===200&&b.id===id&&m.rows.length===1&&m.count("accepted")===1;}},
{...{"id":"P22","group":"recovery","name":"Worker unavailable, deferral not authorized","expected":"503 and no command"},test:m=>m.admit(makeRequest({worker:false})).code===503&&m.rows.length===0},
{...{"id":"P23","group":"recovery","name":"Worker unavailable, explicit durable deferral permitted","expected":"Durable acceptance and later worker claim"},test:m=>{const r=m.admit(makeRequest({worker:false,allowDefer:true}));return r.code===201&&m.count("accepted")===1&&m.claim(r.id,"worker-recovered")!==null;}},
{...{"id":"P24","group":"recovery","name":"Notification loss after committed acceptance","expected":"Durable command independently claimable"},test:m=>{const r=m.admit(makeRequest(),"notification_lost");m.loseWakeups();return r.code===201&&m.claim(r.id,"worker")!==null;}},
{...{"id":"P25","group":"recovery","name":"Two workers receive same notification","expected":"Only one live claim"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1"),b=m.claim(r.id,"w2");return a!==null&&b===null;}},
{...{"id":"P26","group":"recovery","name":"Worker dies before effect, lease expires","expected":"Reclaim same command with greater generation"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1");m.advance(6);const b=m.claim(r.id,"w2");return !!a&&!!b&&a.id===b.id&&b.generation>a.generation;}},
{...{"id":"P27","group":"recovery","name":"Stale worker tries terminal update after reclaim","expected":"Stale generation cannot alter command; current claim remains"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1");m.advance(6);const b=m.claim(r.id,"w2");return !!a&&!!b&&!m.finish(a,"SUCCESS")&&m.rows[0].state==="running"&&m.rows[0].generation===b.generation;}},
{...{"id":"P28","group":"recovery","name":"Unknown external effect, lease expires","expected":"Reconciliation required; no automatic reclaim"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1");const marked=m.markUnknown(a);m.advance(6);return marked&&m.claim(r.id,"w2")===null&&m.rows[0].state==="reconciliation_required";}},
{...{"id":"P29","group":"terminal","name":"Terminal event write failure","expected":"No terminal state or terminal event committed; effect truth not inferred"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1");return !m.finish(a,"SUCCESS","terminal_event_write")&&m.rows[0].state==="running"&&m.count("terminal")===0;}},
{...{"id":"P30","group":"terminal","name":"Duplicate terminal receipt","expected":"Idempotent acknowledgement; one terminal event"},test:m=>{const r=m.admit(makeRequest()),a=m.claim(r.id,"w1");return m.finish(a,"SUCCESS")&&m.finish(a,"SUCCESS")&&m.rows[0].state==="completed"&&m.count("terminal")===1;}}
];
function execute() {
  const rows=[];
  for(const scenario of cases)for(const design of designs){
    const model=new AdmissionModel(design);
    let passed=false,error=null;
    try{passed=scenario.test(model)===true;}catch(e){error=String(e);}
    rows.push({pass:scenario.id,group:scenario.group,scenario:scenario.name,expected:scenario.expected,design:design.id,passed,error,observation:model.snapshot()});
  }
  const scores=designs.map(d=>({id:d.id,name:d.name,passed:rows.filter(r=>r.design===d.id&&r.passed).length,failed:rows.filter(r=>r.design===d.id&&!r.passed).map(r=>r.pass)}));
  if(rows.length!==90||rows.some(r=>r.error)||scores[2].passed!==30)throw Error("model qualification failed: "+JSON.stringify(scores));
  return {schema_version:1,evidence_class:"design_model_not_runtime",source_sha:"bd0943c5eefc2baafbdcfa93f9ec358da3ee2e6c",authority_sha:"01cd7f2f4a344b952b9243884c9b827680b00460",prebuild,designs,scores,passes:cases.length,executions:rows.length,rows,selected:"C",limitations:["Atomicity, serialization, fencing and authorization are modeled, not actual PostgreSQL or application proof.","Candidate A is a hypothetical guarded route, not literal current source.","Candidate B is a hypothetical dual-write design.","Budget is an authorization cap, not a treasury reservation or money proof.","All operations sequential; two-worker contention is a deterministic ordering, not concurrent DB transactions.","External effect state is injected; no provider effects are performed.","No policy or schema approval inferred."]};
}
console.log(JSON.stringify(execute(),null,2));
