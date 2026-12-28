// Transport only: Cloudflare Access is the outer gate. Native Nested
// Authorization and its tenant-specific decisions remain authoritative.
const ORIGIN = 'https://api.nested-ai.net';
const encoder = new TextEncoder();
const decoder = new TextDecoder();
let keyCache;

function bytes(segment) {
  if (!/^[A-Za-z0-9_-]+$/.test(segment)) throw new Error('invalid base64url');
  const s = segment.replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(s.padEnd(Math.ceil(s.length / 4) * 4, '=')), c => c.charCodeAt(0));
}
function object(segment) { return JSON.parse(decoder.decode(bytes(segment))); }

async function verifyAccess(request, env, fetcher) {
  try {
    const issuer = env.ACCESS_ISSUER;
    const aud = env.ACCESS_AUDIENCE;
    if (!issuer || !aud || !/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) return false;
    const jwt = request.headers.get('Cf-Access-Jwt-Assertion');
    if (!jwt || jwt.length > 16384) return false;
    const [header, body, signature, extra] = jwt.split('.');
    if (!header || !body || !signature || extra !== undefined) return false;
    const h = object(header), c = object(body);
    const now = Math.floor(Date.now() / 1000);
    if (h.alg !== 'RS256' || typeof h.kid !== 'string' || c.iss !== issuer ||
        !(Array.isArray(c.aud) && c.aud.includes(aud)) ||
        !Number.isFinite(c.exp) || c.exp <= now ||
        (c.nbf !== undefined && (!Number.isFinite(c.nbf) || c.nbf > now)) ||
        typeof c.email !== 'string' || !c.email) return false;
    if (!keyCache || keyCache.issuer !== issuer || keyCache.expires <= now) {
      const reply = await fetcher(issuer + '/cdn-cgi/access/certs', { redirect: 'error' });
      if (!reply.ok) return false;
      const jwks = await reply.json();
      if (!Array.isArray(jwks.keys)) return false;
      keyCache = { issuer, expires: now + 60, keys: jwks.keys };
    }
    const jwk = keyCache.keys.find(k => k.kid === h.kid && k.kty === 'RSA' && (!k.alg || k.alg === 'RS256'));
    if (!jwk) return false;
    const key = await crypto.subtle.importKey('jwk', jwk, {name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'}, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, bytes(signature), encoder.encode(header + '.' + body));
  } catch { return false; }
}

function error(status, detail) {
  return Response.json({detail}, {status, headers:{'Cache-Control':'no-store'}});
}

export async function handle(request, env, fetcher = fetch) {
  if (!await verifyAccess(request, env, fetcher)) return error(403, 'Access required');
  const url = new URL(request.url);
  const path = url.pathname;
  if (!(path === '/api' || path.startsWith('/api/') || path === '/health')) {
    return env.ASSETS.fetch(request);
  }
  if (!env.CF_ACCESS_CLIENT_ID || !env.CF_ACCESS_CLIENT_SECRET) return error(503, 'Backend not configured');
  const upstream = new URL(ORIGIN);
  upstream.pathname = path;
  upstream.search = url.search;
  const headers = new Headers(request.headers);
  // The browser cannot supply upstream service credentials or forwarded identity.
  for (const key of [...headers.keys()]) {
    if (key.startsWith('cf-') || key.startsWith('x-forwarded-') ||
        ['forwarded','host','connection','proxy-authorization','transfer-encoding','upgrade','content-length'].includes(key)) headers.delete(key);
  }
  const cookies = (headers.get('Cookie') || '').split(';').filter(c => c.trim().split('=')[0].toLowerCase() !== 'cf_authorization');
  if (cookies.filter(x => x.trim()).length) headers.set('Cookie', cookies.join(';')); else headers.delete('Cookie');
  headers.set('CF-Access-Client-Id', env.CF_ACCESS_CLIENT_ID);
  headers.set('CF-Access-Client-Secret', env.CF_ACCESS_CLIENT_SECRET);
  headers.set('Cache-Control', 'no-store');
  let reply;
  try {
    reply = await fetcher(upstream.toString(), {
      method: request.method, headers, body: ['GET','HEAD'].includes(request.method) ? undefined : request.body,
      redirect: 'manual', cache: 'no-store',
    });
  } catch { return error(502, 'Nested backend unreachable'); }
  const responseHeaders = new Headers(reply.headers);
  // The API Access application may issue its own cookie. Never let it
  // replace the separate frontend Access session on the browser's origin.
  const upstreamCookies = typeof reply.headers.getSetCookie === 'function'
    ? reply.headers.getSetCookie() : reply.headers.getAll('Set-Cookie');
  responseHeaders.delete('Set-Cookie');
  for (const cookie of upstreamCookies) {
    if (cookie.trim().split('=', 1)[0].toLowerCase() !== 'cf_authorization') {
      responseHeaders.append('Set-Cookie', cookie);
    }
  }
  responseHeaders.set('Cache-Control', 'private, no-store');
  if (responseHeaders.has('Location')) {
    let location;
    try { location = new URL(responseHeaders.get('Location'), upstream); } catch { return error(502, 'Invalid backend redirect'); }
    if (location.origin !== ORIGIN) return error(502, 'Unexpected backend redirect');
    responseHeaders.set('Location', url.origin + location.pathname + location.search + location.hash);
  }
  return new Response(reply.body, {status: reply.status, statusText: reply.statusText, headers: responseHeaders});
}
export default {fetch(request, env) {return handle(request, env);}};
