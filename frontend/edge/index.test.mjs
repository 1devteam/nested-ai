import test from 'node:test';
import assert from 'node:assert/strict';
import {generateKeyPairSync, sign} from 'node:crypto';
import {handle} from './index.mjs';

const issuer = 'https://test.cloudflareaccess.com';
const {privateKey, publicKey} = generateKeyPairSync('rsa',{modulusLength:2048});
const jwk = {...publicKey.export({format:'jwk'}),kid:'test',alg:'RS256'};
const env = {ACCESS_ISSUER:issuer,ACCESS_AUDIENCE:'frontend-test',CF_ACCESS_CLIENT_ID:'server-id',CF_ACCESS_CLIENT_SECRET:'server-secret',ASSETS:{fetch:async()=>new Response('real SPA')}};
const encode = x=>Buffer.from(JSON.stringify(x)).toString('base64url');
function token(overrides={}) {
  const p = encode({alg:'RS256',kid:'test'})+'.'+encode({iss:issuer,aud:['frontend-test'],exp:Math.floor(Date.now()/1000)+60,email:'example@example.test',...overrides});
  return p+'.'+sign('RSA-SHA256',Buffer.from(p),privateKey).toString('base64url');
}
function request(path, jwt=token(), headers={}, method='GET', body) {
  return new Request('https://app.nested-ai.net'+path,{method,body,headers:{'Cf-Access-Jwt-Assertion':jwt,...headers}});
}
function transport(f) {
  return async (url, init)=>url===issuer+'/cdn-cgi/access/certs' ? Response.json({keys:[jwk]}) : f(url,init);
}
test('missing, forged, expired and wrong-audience identities never reach assets or origin',async()=>{
  const fail=transport(()=>assert.fail('upstream was called'));
  for(const jwt of ['',token({aud:['another']}),token({exp:1}),token().replace(/\.[^.]+$/,'.AAAA')]) {
    assert.equal((await handle(request('/api/v1/agents',jwt),env,fail)).status,403);
    assert.equal((await handle(request('/',jwt),env,fail)).status,403);
  }
});
test('static application and backend-not-configured stay distinct',async()=>{
  const fail=transport(()=>assert.fail('upstream was called'));
  assert.equal(await (await handle(request('/missions'),env,fail)).text(),'real SPA');
  assert.equal((await handle(request('/api/v1/agents'),{...env,CF_ACCESS_CLIENT_SECRET:''},fail)).status,503);
});
test('real bearer, app cookie, method, body and query preserved; fake Access credentials removed',async()=>{
  const result=await handle(request('/api/v1/mission?x=1',token(),{
    Authorization:'Bearer nested-native-token',Cookie:'CF_Authorization=cloud-token; session=app-cookie',
    'CF-Access-Client-Id':'spoof','CF-Access-Client-Secret':'spoof','X-Forwarded-For':'spoof','Idempotency-Key':'test-key'
  },'POST','{}'),env,transport(async(url,i)=>{
    assert.equal(url,'https://api.nested-ai.net/api/v1/mission?x=1');
    assert.equal(i.method,'POST'); assert.equal(await new Response(i.body).text(),'{}');
    assert.equal(i.headers.get('Authorization'),'Bearer nested-native-token');
    assert.equal(i.headers.get('Cookie').trim(),'session=app-cookie');
    assert.equal(i.headers.get('CF-Access-Client-Id'),'server-id');
    assert.equal(i.headers.get('CF-Access-Client-Secret'),'server-secret');
    assert.equal(i.headers.get('Cf-Access-Jwt-Assertion'),null);
    assert.equal(i.headers.get('X-Forwarded-For'),null);
    assert.equal(i.headers.get('Idempotency-Key'),'test-key');
    assert.equal(i.redirect,'manual'); assert.equal(i.cache,'no-store');
    const headers = new Headers();
    headers.append('Set-Cookie','CF_Authorization=api-token; HttpOnly');
    headers.append('Set-Cookie','session=renewed; HttpOnly');
    return new Response('native rejection',{status:401,headers});
  }));
  assert.equal(result.status,401); assert.equal(result.headers.get('Set-Cookie'),'session=renewed; HttpOnly');
  assert.equal(result.headers.get('Cache-Control'),'private, no-store');
});
test('origin redirects stay same-origin; external redirects blocked',async()=>{
  const one=await handle(request('/api'),env,transport(()=>Response.redirect('https://api.nested-ai.net/api/',307)));
  assert.equal(one.headers.get('Location'),'https://app.nested-ai.net/api/');
  const two=await handle(request('/health'),env,transport(()=>Response.redirect('https://example.org/',302)));
  assert.equal(two.status,502);
});
