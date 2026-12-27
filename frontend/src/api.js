export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function errorMessage(payload, fallback) {
  const detail = payload?.detail ?? payload?.message ?? payload?.error;
  if (Array.isArray(detail)) return detail.map(x => x.msg || 'Invalid field').join('; ');
  return typeof detail === 'string' ? detail : fallback;
}

export async function api(path, { token, method = 'GET', body, signal, form = false } = {}) {
  const headers = new Headers();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (body !== undefined) headers.set('Content-Type', form ? 'application/x-www-form-urlencoded' : 'application/json');
  const response = await fetch(path, {
    method, headers, signal, cache: 'no-store',
    body: body === undefined ? undefined : form ? new URLSearchParams(body) : JSON.stringify(body),
  });
  let payload;
  try { payload = await response.json(); } catch { payload = null; }
  if (!response.ok) throw new ApiError(errorMessage(payload, `Request failed (${response.status})`), response.status);
  return payload;
}

export function parseEvent(record) {
  let event = 'message';
  const data = [];
  for (const line of record.split(/\r?\n/)) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
  }
  if (!data.length) return null;
  return { event, data: JSON.parse(data.join('\n')) };
}

export async function streamEvents(path, { token, method = 'GET', body, signal, onEvent }) {
  const headers = new Headers({ Accept: 'text/event-stream' });
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (body !== undefined) headers.set('Content-Type', 'application/json');
  const response = await fetch(path, {
    method, headers, signal, cache: 'no-store',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let payload;
    try { payload = await response.json(); } catch { payload = null; }
    throw new ApiError(errorMessage(payload, `Stream failed (${response.status})`), response.status);
  }
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new ApiError('The backend did not return an event stream.');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let boundary;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const record = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const parsed = parseEvent(record);
        if (parsed) onEvent(parsed.event, parsed.data);
      }
      if (done) break;
    }
    if (buffer.trim()) {
      const parsed = parseEvent(buffer);
      if (parsed) onEvent(parsed.event, parsed.data);
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

let specPromise;
async function getSpec() {
  if (!specPromise) specPromise = api('/openapi.json').catch(() => null);
  return specPromise;
}

function deref(spec, schema) {
  if (!schema || !schema.$ref) return schema || {};
  return schema.$ref.split('/').slice(1).reduce((node, key) => node?.[key], spec) || {};
}

async function authOperation(mode, fields) {
  const spec = await getSpec();
  const matcher = mode === 'login' ? /\/(?:login|signin|sign-in)$/i : /\/(?:signup|sign-up|register)$/i;
  const path = Object.keys(spec?.paths || {}).find(p => p.startsWith('/api/auth/') && matcher.test(p) && spec.paths[p]?.post)
    || `/api/auth/${mode === 'login' ? 'login' : 'signup'}`;
  const content = spec?.paths?.[path]?.post?.requestBody?.content || {};
  const form = !content['application/json'] && Boolean(content['application/x-www-form-urlencoded']);
  const schema = deref(spec, content[form ? 'application/x-www-form-urlencoded' : 'application/json']?.schema);
  const aliases = {
    ...fields, username: fields.email, full_name: fields.name,
    default_budget: fields.budget, delivery_address: fields.address,
    confirm_password: fields.password, password_confirmation: fields.password,
  };
  const body = schema.properties
    ? Object.fromEntries(Object.keys(schema.properties).filter(key => aliases[key] !== undefined).map(key => [key, aliases[key]]))
    : (mode === 'login' ? { email: fields.email, password: fields.password } : fields);
  return { path, body, form };
}

export async function signIn(fields, mode) {
  if (mode === 'demo') {
    const result = await api('/api/eval/token', { method: 'POST', body: {
      city: fields.city, diet: fields.diet, allergens: fields.allergens, budget: Number(fields.budget),
    }});
    if (!result?.token) throw new ApiError('Demo token was not returned.');
    return result.token;
  }
  const operation = await authOperation(mode, fields);
  const response = await api(operation.path, { method: 'POST', body: operation.body, form: operation.form });
  const token = response?.access_token || response?.token;
  if (token) return token;
  if (mode === 'signup') {
    const login = await authOperation('login', fields);
    const result = await api(login.path, { method: 'POST', body: login.body, form: login.form });
    if (result?.access_token || result?.token) return result.access_token || result.token;
  }
  throw new ApiError('No access token was returned. Please sign in.');
}

export const money = value => {
  const number = Number(value ?? 0);
  return Number.isFinite(number) ? new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR', maximumFractionDigits: 2, minimumFractionDigits: 0,
  }).format(number) : '—';
};
