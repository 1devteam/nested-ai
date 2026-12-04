// Reproduce PRE-03 against the unchanged SIM-03 candidate. Synthetic model only.
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
const source=readFileSync(new URL("./sim03.mjs",import.meta.url),"utf8");
const start=source.indexOf("function request("),end=source.indexOf("const cases=");
assert.ok(start>=0 && end>start,"Original model boundary changed");
const {Scheduler,request}=new Function(source.slice(start,end)+"\nreturn {Scheduler,request};")();
const probes=[
["PC01","cap replay",false,m=>{m.get(request()).max=1;m.submit(request(),"lost_ack");return m.submit(request()).status==="existing";}],
["PC02","pause replay",false,m=>{m.submit(request(),"lost_ack");m.pause(request());return m.submit(request()).status==="existing";}],
["PC03","delete replay",false,m=>{m.submit(request(),"lost_ack");m.remove(request());return m.submit(request()).status==="existing";}],
["PC04","UTC alias",false,m=>{m.submit(request());m.submit(request({slot:"2026-12-04T06:00:00-06:00"}));return m.commands.length===1;}],
["PC05","unknown trigger kind",false,m=>m.submit(request({kind:"other"})).status==="denied"],
["PC06","unsupported completion",false,m=>{const a=m.submit(request());return !m.project(a.id,"succeeded",1,true);}],
["PC07","illegal backward transition",false,m=>{const a=m.submit(request());m.project(a.id,"executing",1);return !m.project(a.id,"queued",2);}],
["PC08","missing command control",true,m=>!m.project("unknown","succeeded",1,true)],
["PC09","duplicate before cap control",true,m=>{const a=m.submit(request());return m.submit(request()).id===a.id&&m.commands.length===1;}]
];
const rows=probes.map(([id,name,baseline,probe])=>{const m=new Scheduler("C");return {id,name,baseline,passed:probe(m)===true,trace:m.trace,state:m.snap()};});
console.log(JSON.stringify({evidence_class:"source_model",qualification:"NOT_RUNTIME_PROOF",rows},null,2));
for(const row of rows)assert.equal(row.passed,row.baseline,row.id+" baseline reproduction mismatch");
