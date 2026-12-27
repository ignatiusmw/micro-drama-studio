import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '..');

const CHECKOUT_PATH = path.join(REPO_ROOT, 'functions', 'api', 'checkout.js');
const VERIFY_PATH = path.join(REPO_ROOT, 'functions', 'api', 'verify-session.js');

async function loadHandlerModule(filePath) {
  await fs.access(filePath);
  const url = `${pathToFileURL(filePath).href}?t=${Date.now()}_${Math.random()}`;
  return import(url);
}

function getPostHandler(mod) {
  return mod.onRequestPost || mod.onRequest || mod.default;
}

function getGetHandler(mod) {
  return mod.onRequestGet || mod.onRequest || mod.default;
}

async function withMockFetch(mockImpl, fn) {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = mockImpl;
  try {
    return await fn();
  } finally {
    globalThis.fetch = originalFetch;
  }
}

test('checkout.js exists and complies with zero-build ESM rules', async () => {
  const src = await fs.readFile(CHECKOUT_PATH, 'utf8');
  assert.ok(src.trim().length > 0, 'checkout.js must not be empty');
  assert.equal(/\brequire\s*\(/.test(src), false, 'checkout.js must not use CommonJS require()');
  assert.equal(/\bmodule\.exports\b/.test(src), false, 'checkout.js must not use module.exports');
  const bareImports = [...src.matchAll(/from\s+['"]([^'"]+)['"]/g)].map((m) => m[1]);
  for (const spec of bareImports) {
    assert.ok(
      spec.startsWith('./') || spec.startsWith('../') || spec.startsWith('node:'),
      `Forbidden external/npm import in checkout.js: ${spec}`
    );
  }
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  assert.equal(typeof getPostHandler(mod), 'function', 'checkout.js must export onRequestPost or onRequest');
});

test('verify-session.js exists and complies with zero-build ESM rules', async () => {
  const src = await fs.readFile(VERIFY_PATH, 'utf8');
  assert.ok(src.trim().length > 0, 'verify-session.js must not be empty');
  assert.equal(/\brequire\s*\(/.test(src), false, 'verify-session.js must not use CommonJS require()');
  assert.equal(/\bmodule\.exports\b/.test(src), false, 'verify-session.js must not use module.exports');
  const bareImports = [...src.matchAll(/from\s+['"]([^'"]+)['"]/g)].map((m) => m[1]);
  for (const spec of bareImports) {
    assert.ok(
      spec.startsWith('./') || spec.startsWith('../') || spec.startsWith('node:'),
      `Forbidden external/npm import in verify-session.js: ${spec}`
    );
  }
  const mod = await loadHandlerModule(VERIFY_PATH);
  assert.equal(typeof getGetHandler(mod), 'function', 'verify-session.js must export onRequestGet or onRequest');
});

test('POST /api/checkout with valid body calls Stripe and returns 200 { id, url }', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);
  assert.equal(typeof handler, 'function');

  let calledUrl = '';
  let calledHeaders = null;
  let calledMethod = '';
  let calledBody = '';

  await withMockFetch(
    async (url, init = {}) => {
      calledUrl = String(url);
      calledMethod = init.method || 'GET';
      calledHeaders = new Headers(init.headers || {});
      calledBody = String(init.body || '');
      return new Response(
        JSON.stringify({ id: 'cs_test_valid_001', url: 'https://checkout.stripe.com/c/pay/cs_test_valid_001' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          episode: 'ep04',
          success_url: 'https://micro-drama-studio.pages.dev/?session_id={CHECKOUT_SESSION_ID}',
          cancel_url: 'https://micro-drama-studio.pages.dev/',
        }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      assert.equal(res.headers.get('access-control-allow-origin'), '*');
      assert.equal(res.headers.get('cache-control'), 'no-store');
      const data = await res.json();
      assert.equal(data.id, 'cs_test_valid_001');
      assert.ok(typeof data.url === 'string' && data.url.startsWith('https://checkout.stripe.com/'));
      assert.equal(calledUrl, 'https://api.stripe.com/v1/checkout/sessions');
      assert.equal(calledMethod.toUpperCase(), 'POST');
      assert.equal(calledHeaders.get('authorization'), 'Bearer sk_test_dummy_key');

      const params = new URLSearchParams(calledBody);
      assert.equal(params.get('mode'), 'payment');
      assert.equal(params.get('line_items[0][price_data][currency]'), 'usd');
      assert.equal(params.get('line_items[0][price_data][unit_amount]'), '499');
      assert.equal(params.get('line_items[0][quantity]'), '1');
      assert.equal(params.get('metadata[episode]'), 'ep04');
      assert.equal(
        params.get('success_url'),
        'https://micro-drama-studio.pages.dev/?session_id={CHECKOUT_SESSION_ID}'
      );
      assert.equal(params.get('cancel_url'), 'https://micro-drama-studio.pages.dev/');
    }
  );
});

test('POST /api/checkout with empty/optional body succeeds with defaults', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  await withMockFetch(
    async () =>
      new Response(
        JSON.stringify({ id: 'cs_test_default_002', url: 'https://checkout.stripe.com/c/pay/cs_test_default_002' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      ),
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      const data = await res.json();
      assert.equal(data.id, 'cs_test_default_002');
      assert.ok(data.url);
    }
  );
});

test('POST /api/checkout without STRIPE_SECRET_KEY returns 500 { error }', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ episode: 'ep04' }),
  });
  const res = await handler({ request, env: {} });
  assert.ok(res.status >= 500 && res.status < 600, `Expected 5xx, got ${res.status}`);
  const data = await res.json();
  assert.ok(typeof data.error === 'string' && data.error.length > 0);
});

test('POST /api/checkout propagates Stripe API error as 4xx/5xx { error }', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  await withMockFetch(
    async () =>
      new Response(
        JSON.stringify({ error: { message: 'Invalid API Key provided' } }),
        { status: 401, headers: { 'content-type': 'application/json' } }
      ),
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ episode: 'ep04' }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_bad' } });
      assert.ok(res.status >= 400, `Expected 4xx/5xx, got ${res.status}`);
      const data = await res.json();
      assert.ok(typeof data.error === 'string' && data.error.length > 0);
    }
  );
});

test('checkout.js rejects non-POST methods (GET, PUT, DELETE, PATCH) and handles OPTIONS', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  if (typeof mod.onRequestPost === 'function' && typeof mod.onRequest === 'undefined') {
    for (const methodFn of ['onRequestGet', 'onRequestPut', 'onRequestDelete', 'onRequestPatch']) {
      assert.equal(typeof mod[methodFn], 'undefined', `checkout.js must not export ${methodFn}`);
    }
  } else {
    for (const method of ['GET', 'PUT', 'DELETE', 'PATCH']) {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', { method });
      const res = await mod.onRequest({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy' } });
      assert.equal(res.status, 405, `Expected 405 for ${method}`);
    }
  }
  assert.equal(typeof mod.onRequestOptions, 'function', 'checkout.js must export onRequestOptions');
  const optRes = await mod.onRequestOptions();
  assert.equal(optRes.status, 204);
  assert.equal(optRes.headers.get('access-control-allow-origin'), '*');
});

test('POST /api/checkout rejects malformed JSON and non-object JSON bodies with 400', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  let fetchCalled = false;
  await withMockFetch(
    async () => {
      fetchCalled = true;
      return new Response('{}', { status: 200 });
    },
    async () => {
      for (const badBody of ['{bad', '[]', 'null', '123', '"str"']) {
        const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: badBody,
        });
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 400, `Expected 400 for body ${badBody}, got ${res.status}`);
        const data = await res.json();
        assert.ok(typeof data.error === 'string' && data.error.length > 0);
      }
      assert.equal(fetchCalled, false, 'Invalid JSON body must not trigger Stripe API call');
    }
  );
});

test('POST /api/checkout rejects open-redirect success_url/cancel_url and falls back to same-origin', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  let calledBody = '';
  await withMockFetch(
    async (_url, init = {}) => {
      calledBody = String(init.body || '');
      return new Response(
        JSON.stringify({ id: 'cs_test_safe_003', url: 'https://checkout.stripe.com/c/pay/cs_test_safe_003' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          episode: 'ep05',
          success_url: 'https://evil.com/phish',
          cancel_url: 'javascript:alert(1)',
        }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      const params = new URLSearchParams(calledBody);
      assert.equal(
        params.get('success_url'),
        'https://micro-drama-studio.pages.dev/?session_id={CHECKOUT_SESSION_ID}'
      );
      assert.equal(params.get('cancel_url'), 'https://micro-drama-studio.pages.dev/');
    }
  );
});

test('POST /api/checkout handles Stripe 5xx, non-JSON error body, and network failure gracefully', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  // 1. Stripe 503 with HTML error body
  await withMockFetch(
    async () =>
      new Response('<html><body>503 Service Unavailable</body></html>', {
        status: 503,
        headers: { 'content-type': 'text/html' },
      }),
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ episode: 'ep04' }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 503);
      const data = await res.json();
      assert.ok(typeof data.error === 'string' && data.error.length > 0);
    }
  );

  // 2. Network error (fetch rejects)
  await withMockFetch(
    async () => {
      throw new Error('ECONNRESET sk_test_secret_must_not_leak');
    },
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ episode: 'ep04' }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_secret_must_not_leak' } });
      assert.equal(res.status, 502);
      const text = await res.text();
      assert.equal(text.includes('sk_test_secret_must_not_leak'), false, 'Secret must never leak in error response');
    }
  );
});

test('GET /api/verify-session with paid session returns 200 { paid: true, ... }', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  let calledUrl = '';
  await withMockFetch(
    async (url) => {
      calledUrl = String(url);
      return new Response(
        JSON.stringify({
          id: 'cs_test_paid123',
          status: 'complete',
          payment_status: 'paid',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_paid123',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      assert.equal(res.headers.get('access-control-allow-origin'), '*');
      assert.equal(res.headers.get('cache-control'), 'no-store');
      const data = await res.json();
      assert.equal(data.paid, true);
      assert.equal(data.status, 'complete');
      assert.equal(data.payment_status, 'paid');
      assert.equal(data.session_id, 'cs_test_paid123');
      assert.equal(calledUrl, 'https://api.stripe.com/v1/checkout/sessions/cs_test_paid123');
    }
  );
});

test('GET /api/verify-session with unpaid session returns { paid: false }', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  await withMockFetch(
    async () =>
      new Response(
        JSON.stringify({
          id: 'cs_test_unpaid123',
          status: 'open',
          payment_status: 'unpaid',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      ),
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_unpaid123',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.ok([200, 400, 402].includes(res.status), `Unexpected status ${res.status}`);
      const data = await res.json();
      assert.equal(data.paid, false);
    }
  );
});

test('GET /api/verify-session with missing session_id returns 400 { paid: false, error }', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  const request = new Request('https://micro-drama-studio.pages.dev/api/verify-session', { method: 'GET' });
  const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
  assert.equal(res.status, 400);
  const data = await res.json();
  assert.equal(data.paid, false);
  assert.ok(typeof data.error === 'string' && data.error.length > 0);
});

test('GET /api/verify-session rejects forged/malformed session_id without calling Stripe', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  let fetchCalled = false;
  await withMockFetch(
    async () => {
      fetchCalled = true;
      return new Response('{}', { status: 200 });
    },
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=../../etc/passwd',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 400);
      const data = await res.json();
      assert.equal(data.paid, false);
      assert.equal(fetchCalled, false, 'Malformed session_id must be rejected before calling Stripe');
    }
  );
});

test('GET /api/verify-session when Stripe returns 404 returns { paid: false, error }', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  await withMockFetch(
    async () =>
      new Response(
        JSON.stringify({ error: { message: 'No such checkout.session' } }),
        { status: 404, headers: { 'content-type': 'application/json' } }
      ),
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_missing999',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.ok([400, 404].includes(res.status), `Expected 400 or 404, got ${res.status}`);
      const data = await res.json();
      assert.equal(data.paid, false);
      assert.ok(typeof data.error === 'string' && data.error.length > 0);
    }
  );
});

test('GET /api/verify-session without STRIPE_SECRET_KEY or with pk_ key returns 500 { paid: false, error }', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  for (const env of [{}, { STRIPE_SECRET_KEY: 'pk_test_123' }]) {
    const request = new Request(
      'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_valid123',
      { method: 'GET' }
    );
    const res = await handler({ request, env });
    assert.equal(res.status, 500, `Expected 500 for env ${JSON.stringify(env)}`);
    assert.equal(res.headers.get('access-control-allow-origin'), '*');
    assert.equal(res.headers.get('cache-control'), 'no-store');
    const data = await res.json();
    assert.equal(data.paid, false);
    assert.ok(typeof data.error === 'string' && data.error.length > 0);
  }
});

test('verify-session.js rejects non-GET methods (POST, PUT, DELETE) and handles OPTIONS', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  if (typeof mod.onRequestGet === 'function' && typeof mod.onRequest === 'undefined') {
    for (const methodFn of ['onRequestPost', 'onRequestPut', 'onRequestDelete']) {
      assert.equal(typeof mod[methodFn], 'undefined', `verify-session.js must not export ${methodFn}`);
    }
  } else {
    for (const method of ['POST', 'PUT', 'DELETE']) {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_valid123',
        { method }
      );
      const res = await mod.onRequest({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy' } });
      assert.equal(res.status, 405, `Expected 405 for ${method}`);
    }
  }
  assert.equal(typeof mod.onRequestOptions, 'function', 'verify-session.js must export onRequestOptions');
  const optRes = await mod.onRequestOptions();
  assert.equal(optRes.status, 204);
  assert.equal(optRes.headers.get('access-control-allow-origin'), '*');
});

test('GET /api/verify-session rejects session_id edge cases (cs_live_, query injection, whitespace)', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  let fetchCalled = false;
  await withMockFetch(
    async () => {
      fetchCalled = true;
      return new Response('{}', { status: 200 });
    },
    async () => {
      for (const badId of ['cs_live_', 'cs_test_abc%3Fexpand%3Dfoo', '%20%20']) {
        const request = new Request(
          `https://micro-drama-studio.pages.dev/api/verify-session?session_id=${badId}`,
          { method: 'GET' }
        );
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 400, `Expected 400 for session_id=${badId}`);
        const data = await res.json();
        assert.equal(data.paid, false);
      }
      assert.equal(fetchCalled, false, 'Edge-case invalid session_id must be rejected before calling Stripe');
    }
  );
});

test('GET /api/verify-session handles Stripe 5xx, non-JSON error body, and network error gracefully', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  // 1. Stripe 502 with non-JSON error body
  await withMockFetch(
    async () => new Response('Bad Gateway', { status: 502, headers: { 'content-type': 'text/plain' } }),
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_valid123',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 502);
      const data = await res.json();
      assert.equal(data.paid, false);
      assert.ok(typeof data.error === 'string' && data.error.length > 0);
    }
  );

  // 2. Network error (fetch rejects)
  await withMockFetch(
    async () => {
      throw new Error('network timeout sk_test_secret_verify_leak');
    },
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_valid123',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_secret_verify_leak' } });
      assert.equal(res.status, 502);
      const text = await res.text();
      assert.equal(text.includes('sk_test_secret_verify_leak'), false, 'Secret must never leak in error response');
    }
  );
});

// --- Tier 5 Adversarial Contract Tests ---

test('T5-CHK-01: POST /api/checkout rejects userinfo, subdomain confusion, HTTP downgrade, port mismatch, and non-HTTP schemes', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  const badUrls = [
    'https://user:pass@micro-drama-studio.pages.dev/',
    'https://micro-drama-studio.pages.dev@evil.com/',
    'https://micro-drama-studio.pages.dev.evil.com/',
    'https://micro-drama-studio.pages.dev:8443/',
    'http://micro-drama-studio.pages.dev/',
    '//evil.com/phish',
    'data:text/html,<script>alert(1)</script>',
    'file:///etc/passwd',
    'vbscript:msgbox(1)',
  ];

  for (const badUrl of badUrls) {
    let calledBody = '';
    await withMockFetch(
      async (_url, init = {}) => {
        calledBody = String(init.body || '');
        return new Response(
          JSON.stringify({ id: 'cs_test_t5_01', url: 'https://checkout.stripe.com/c/pay/cs_test_t5_01' }),
          { status: 200, headers: { 'content-type': 'application/json' } }
        );
      },
      async () => {
        const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            episode: 'ep04',
            success_url: badUrl,
            cancel_url: badUrl,
          }),
        });
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 200);
        const params = new URLSearchParams(calledBody);
        assert.equal(
          params.get('success_url'),
          'https://micro-drama-studio.pages.dev/?session_id={CHECKOUT_SESSION_ID}',
          `Bad success_url was not rejected: ${badUrl}`
        );
        assert.equal(
          params.get('cancel_url'),
          'https://micro-drama-studio.pages.dev/',
          `Bad cancel_url was not rejected: ${badUrl}`
        );
      }
    );
  }
});

test('T5-CHK-02: POST /api/checkout blocks localhost redirect from prod origin but allows localhost from local origin', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  // Prod origin must NOT allow http://localhost:9999
  let prodBody = '';
  await withMockFetch(
    async (_url, init = {}) => {
      prodBody = String(init.body || '');
      return new Response(
        JSON.stringify({ id: 'cs_test_t5_02', url: 'https://checkout.stripe.com/c/pay/cs_test_t5_02' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          episode: 'ep04',
          success_url: 'http://localhost:9999/steal',
          cancel_url: 'http://127.0.0.1:8080/steal',
        }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      const params = new URLSearchParams(prodBody);
      assert.equal(params.get('success_url'), 'https://micro-drama-studio.pages.dev/?session_id={CHECKOUT_SESSION_ID}');
      assert.equal(params.get('cancel_url'), 'https://micro-drama-studio.pages.dev/');
    }
  );

  // Local origin allows localhost redirect
  let localBody = '';
  await withMockFetch(
    async (_url, init = {}) => {
      localBody = String(init.body || '');
      return new Response(
        JSON.stringify({ id: 'cs_test_t5_02b', url: 'https://checkout.stripe.com/c/pay/cs_test_t5_02b' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const request = new Request('http://127.0.0.1:8788/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          episode: 'ep04',
          success_url: 'http://localhost:3000/?session_id={CHECKOUT_SESSION_ID}',
          cancel_url: 'http://127.0.0.1:8788/',
        }),
      });
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      const params = new URLSearchParams(localBody);
      assert.equal(params.get('success_url'), 'http://localhost:3000/?session_id={CHECKOUT_SESSION_ID}');
      assert.equal(params.get('cancel_url'), 'http://127.0.0.1:8788/');
    }
  );
});

test('T5-CHK-03: POST /api/checkout validates episode parameter and rejects invalid/non-string values with 400', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  let fetchCalled = false;
  await withMockFetch(
    async () => {
      fetchCalled = true;
      return new Response(
        JSON.stringify({ id: 'cs_test_t5_03', url: 'https://checkout.stripe.com/c/pay/cs_test_t5_03' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      for (const badEp of ['ep00', 'ep11', 'ep99', '../../etc/passwd', '<script>', '', 123, ['ep04'], {}]) {
        const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ episode: badEp }),
        });
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 400, `Expected 400 for episode=${JSON.stringify(badEp)}, got ${res.status}`);
      }
      assert.equal(fetchCalled, false, 'Invalid episode must be rejected before calling Stripe');

      for (const goodEp of ['ep01', 'ep04', 'ep10', 'series']) {
        const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ episode: goodEp }),
        });
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 200, `Expected 200 for valid episode=${goodEp}`);
      }
    }
  );
});

test('T5-CHK-04: POST /api/checkout returns 502 when Stripe 200 returns non-JSON or missing id/url', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);

  for (const badPayload of ['<html>OK</html>', '{}', '{"id":"cs_test_1"}', '{"url":"https://checkout.stripe.com/x"}']) {
    await withMockFetch(
      async () => new Response(badPayload, { status: 200, headers: { 'content-type': 'application/json' } }),
      async () => {
        const request = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ episode: 'ep04' }),
        });
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 502, `Expected 502 for Stripe 200 payload ${badPayload}, got ${res.status}`);
      }
    );
  }
});

test('T5-VER-01: GET /api/verify-session requires BOTH status===complete and payment_status===paid', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  const nonCompleteCases = [
    { id: 'cs_test_exp123', status: 'expired', payment_status: 'paid' },
    { id: 'cs_test_opn123', status: 'open', payment_status: 'paid' },
    { id: 'cs_test_unp123', status: 'complete', payment_status: 'unpaid' },
    { id: 'cs_test_nop123', status: 'complete', payment_status: 'no_payment_required' },
  ];

  for (const payload of nonCompleteCases) {
    await withMockFetch(
      async () => new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } }),
      async () => {
        const request = new Request(
          `https://micro-drama-studio.pages.dev/api/verify-session?session_id=${payload.id}`,
          { method: 'GET' }
        );
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 200);
        const data = await res.json();
        assert.equal(data.paid, false, `Must NOT return paid:true for ${JSON.stringify(payload)}`);
      }
    );
  }
});

test('T5-VER-02: GET /api/verify-session enforces session_id length bounds and rejects duplicate params', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  let fetchCalled = false;
  await withMockFetch(
    async () => {
      fetchCalled = true;
      return new Response('{}', { status: 200 });
    },
    async () => {
      const longId = `cs_test_${'a'.repeat(250)}`;
      for (const query of [
        'session_id=cs_test_a',
        `session_id=${longId}`,
        'session_id=cs_test_valid123&session_id=cs_test_valid456',
      ]) {
        const request = new Request(
          `https://micro-drama-studio.pages.dev/api/verify-session?${query}`,
          { method: 'GET' }
        );
        const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
        assert.equal(res.status, 400, `Expected 400 for query ${query}, got ${res.status}`);
      }
      assert.equal(fetchCalled, false, 'Out-of-bounds or duplicate session_id must not call Stripe');
    }
  );
});

test('T5-VER-03: GET /api/verify-session returns 502 when Stripe 200 returns non-JSON body', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  await withMockFetch(
    async () => new Response('<html>Bad Upstream</html>', { status: 200, headers: { 'content-type': 'text/html' } }),
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_valid123',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 502);
      const data = await res.json();
      assert.equal(data.paid, false);
    }
  );
});

test('POST /api/checkout supports episode ($0.99) and bundle ($19.99) tiers + series_slug', async () => {
  const mod = await loadHandlerModule(CHECKOUT_PATH);
  const handler = getPostHandler(mod);
  const captured = [];

  await withMockFetch(
    async (_url, init = {}) => {
      captured.push(new URLSearchParams(String(init.body || '')));
      return new Response(
        JSON.stringify({ id: 'cs_test_tier_001', url: 'https://checkout.stripe.com/c/pay/cs_test_tier_001' }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    },
    async () => {
      const epReq = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          tier: 'episode',
          series_slug: 'quantum-quarantine',
          series_title: 'Quantum Quarantine',
          episode: 'ep04',
        }),
      });
      const epRes = await handler({ request: epReq, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(epRes.status, 200);
      assert.equal(captured[0].get('line_items[0][price_data][unit_amount]'), '99');
      assert.equal(captured[0].get('metadata[series_slug]'), 'quantum-quarantine');
      assert.equal(captured[0].get('metadata[tier]'), 'episode');

      const bundleReq = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          tier: 'bundle',
          series_slug: 'all-access',
          series_title: 'All-Access Vault',
        }),
      });
      const bundleRes = await handler({ request: bundleReq, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(bundleRes.status, 200);
      assert.equal(captured[1].get('line_items[0][price_data][unit_amount]'), '1999');
      assert.equal(captured[1].get('metadata[unlock_scope]'), 'all_series');

      const badReq = new Request('https://micro-drama-studio.pages.dev/api/checkout', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ tier: 'free_hack' }),
      });
      const badRes = await handler({ request: badReq, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(badRes.status, 400);
    }
  );
});

test('GET /api/verify-session returns tier, series_slug, episode, and unlock_scope when paid', async () => {
  const mod = await loadHandlerModule(VERIFY_PATH);
  const handler = getGetHandler(mod);

  await withMockFetch(
    async () =>
      new Response(
        JSON.stringify({
          id: 'cs_test_meta001',
          status: 'complete',
          payment_status: 'paid',
          amount_total: 1999,
          currency: 'usd',
          metadata: {
            tier: 'bundle',
            series_slug: 'all-access',
            episode: 'series',
            unlock_scope: 'all_series',
          },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      ),
    async () => {
      const request = new Request(
        'https://micro-drama-studio.pages.dev/api/verify-session?session_id=cs_test_meta001',
        { method: 'GET' }
      );
      const res = await handler({ request, env: { STRIPE_SECRET_KEY: 'sk_test_dummy_key' } });
      assert.equal(res.status, 200);
      const data = await res.json();
      assert.equal(data.paid, true);
      assert.equal(data.tier, 'bundle');
      assert.equal(data.series_slug, 'all-access');
      assert.equal(data.unlock_scope, 'all_series');
      assert.equal(data.amount_total, 1999);
    }
  );
});


