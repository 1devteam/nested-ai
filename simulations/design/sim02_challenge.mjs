/** Execute counterexamples against the unmodified SIM-02 comparative model. */
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {validateReceipt} from '../shared/validate-receipt.mjs';
const original=readFileSync(new URL('./sim02.mjs',import.meta.url),'utf8');
let output;
const context=vm.createContext({console:{log:x=>{output=x;}}});
vm.runInContext(original+'\n;globalThis.subject={Model,running};',context,{timeout:5000});
const originalReceipt=validateReceipt(JSON.parse(output));
const saved=JSON.parse(readFileSync(new URL('../../docs/development/evidence/s0/sim02-receipt.json',import.meta.url),'utf8'));
assert.deepEqual(originalReceipt,saved);
const {Model,running}=context.subject;
const cases=[
 ['CH01','Unauthorized same-tenant actor can request cancellation',m=>{running(m);return m.requestCancel('observer','t')===false&&!m.cancel;}],
 ['CH02','Success requires required-effect inventory, not vacuous all()',m=>{m.requiredEffects=['e1'];const a=running(m);return !m.finish(a,'SUCCESS')&&m.state==='executing';}],
 ['CH03','Stop acknowledgement requires independent quiescence evidence',m=>{const a=running(m);m.requestCancel();return !m.stop(a)&&m.state==='executing';}],
 ['CH04','Lease expiry is not proof of cancellation',m=>{running(m);m.requestCancel();m.tick(6);m.recover();return m.state!=='cancelled';}],
 ['CH05','Recovered queued command with prior successful effect must retain partial effect disposition',m=>{const a=running(m);m.effect(a,'e');m.receipt(a,'e','r','SUCCESS');m.tick(6);m.recover();m.requestCancel();return m.state==='cancelled'&&m.project().effect_summary?.successful===1;}],
 ['CH06','Reconciliation requires authenticated provenance, not boolean verified',m=>{const a=running(m);m.effect(a,'e');m.tick(6);m.recover();return !m.reconcile({verified:true,effect:'e',outcome:'SUCCESS',actor:'untrusted'});}],
 ['CH07','Partial reconciliation is durable and versioned',m=>{const a=running(m);m.effect(a,'e1');m.effect(a,'e2');m.tick(6);m.recover();const v=m.version,n=m.events.length;m.reconcile({verified:true,effect:'e1',outcome:'SUCCESS'});return m.version>v&&m.events.length>n;}],
 ['CH08','Reconciliation must persist a receipt, not only an effect outcome',m=>{const a=running(m);m.effect(a,'e');m.tick(6);m.recover();m.reconcile({verified:true,effect:'e',outcome:'SUCCESS',receipt_id:'r'});return Object.hasOwn(m.receipts,'r');}],
 ['CH09','Unknown effect result must not acknowledge terminal completion',m=>{const a=running(m);m.effect(a,'e');return !m.finish(a,'SUCCESS')&&m.state==='reconciliation_required';}],
 ['CH10','Cancellation retry has identity and rejects conflicting payload',m=>{running(m);m.requestCancel('user','t',false,'request-1','reason-a');return !m.requestCancel('user','t',false,'request-1','reason-b');}],
 ['CH11','Definitive success after cancellation requires acceptance evidence ordered before request',m=>{const a=running(m);m.requestCancel();return !m.finish(a,'SUCCESS',{artifact:true})&&m.state==='executing';}],
 ['CH12','Reconciliation state must not retain execution mutation authority',m=>{const a=running(m);m.effect(a,'e');m.finish(a,'SUCCESS');return !m.active(a);}],
 ['CH13','Projection exposes reconciliation separately from active execution',m=>{const a=running(m);m.effect(a,'e');m.tick(6);m.recover();const p=m.project();return p.canonical_state==='reconciliation_required'&&p.status!=='running';}],
 ['CH14','Expired worker cannot produce new effect after reclaim (control)',m=>{const a=running(m);m.tick(6);m.recover();running(m);return !m.effect(a,'e');}],
 ['CH15','Committed terminal state survives direct mutation request (control)',m=>{const a=running(m);m.finish(a,'SUCCESS');return !m.directWrite('api','failed')&&m.state==='succeeded';}]
];
const rows=cases.map(([id,expected,test])=>{const m=new Model('C');const passed=test(m)===true;return {id,expected,passed,observed:m.snap(),trace:m.trace};});
assert.equal(rows.length,15);
assert.deepEqual(rows.filter(x=>x.passed).map(x=>x.id),['CH14','CH15']);
console.log(JSON.stringify({section_id:'SIM-02',schema_version:'1.0.0',evidence_class:'source_model',subject:'37e8ee3f60980f90a4715f4be750a75d9e17001a',original_reproduced:true,passed:rows.filter(x=>x.passed).length,failed:rows.filter(x=>!x.passed).length,rows},null,2));
