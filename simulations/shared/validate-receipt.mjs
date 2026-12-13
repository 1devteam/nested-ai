/** Validate the shared design receipt envelope without changing historical receipts. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const schema=JSON.parse(readFileSync(new URL('./schema-v1.json',import.meta.url),'utf8'));
export function validateReceipt(r){
  assert.equal(r.schema_version,schema.schema_version);
  for(const key of schema.receipt_envelope.required) assert.ok(Object.hasOwn(r,key),key);
  assert.match(r.section_id,/^SIM-0[1-8]$/);
  for(const key of ['source_sha','authority_sha','parent_qualification']) assert.match(r[key],/^[a-f0-9]{40}$/);
  assert.equal(r.authority_sha,schema.source_authority);
  assert.ok(schema.compatibility.evidence_classes.includes(r.evidence_class));
  assert.ok(schema.compatibility.qualification_statuses.includes(r.decision.status));
  assert.deepEqual(r.prebuild.map(p=>p.id),schema.phases.slice(0,3));
  const ids=r.scenarios.map(s=>s.id), designs=r.designs.map(d=>d.id);
  assert.equal(ids.length,new Set(ids).size);
  assert.equal(designs.length,new Set(designs).size);
  assert.equal(ids.length,30);
  assert.ok(designs.length>=2);
  assert.ok(Array.isArray(r.limitations)&&r.limitations.length>0);
  assert.ok(designs.includes(r.decision.selected));
  const keys=new Set();
  for(const row of r.results){
    for(const key of schema.receipt_envelope.result_required) assert.ok(Object.hasOwn(row,key),key);
    assert.ok(ids.includes(row.scenario_id)&&designs.includes(row.design_id));
    const key=JSON.stringify([row.scenario_id,row.design_id]);
    assert.ok(!keys.has(key),'duplicate result');keys.add(key);
    assert.equal(typeof row.passed,'boolean');assert.ok(Array.isArray(row.trace));
    assert.ok(row.observed!==null&&typeof row.observed==='object');
    assert.equal(row.error??null,null);
  }
  assert.equal(keys.size,ids.length*designs.length);
  if(r.scores){
    assert.equal(r.scores.length,designs.length);
    for(const d of designs){
      const rows=r.results.filter(x=>x.design_id===d);
      const score=r.scores.find(x=>x.id===d);
      assert.ok(score);assert.equal(score.passed,rows.filter(x=>x.passed).length);
      assert.deepEqual(score.failed,rows.filter(x=>!x.passed).map(x=>x.scenario_id));
    }
  }
  return r;
}
