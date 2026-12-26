const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
  'Access-Control-Max-Age': '86400',
};

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      ...CORS_HEADERS,
    },
  });
}

function isLocalOrigin(origin) {
  try {
    const parsed = new URL(origin);
    return parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1';
  } catch {
    return false;
  }
}

function isAllowedRedirectUrl(candidate, requestOrigin) {
  if (typeof candidate !== 'string' || !candidate.trim()) {
    return false;
  }
  try {
    const parsed = new URL(candidate.trim());
    if (parsed.username || parsed.password) {
      return false;
    }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      return false;
    }
    const targetIsLocal =
      parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1';
    const requestIsLocal = isLocalOrigin(requestOrigin);
    if (targetIsLocal && !requestIsLocal) {
      return false;
    }
    if (parsed.protocol === 'http:' && !targetIsLocal && parsed.origin !== requestOrigin) {
      return false;
    }
    return (
      parsed.origin === requestOrigin ||
      parsed.origin === 'https://micro-drama-studio.pages.dev' ||
      (targetIsLocal && requestIsLocal)
    );
  } catch {
    return false;
  }
}

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: CORS_HEADERS,
  });
}

export async function onRequestPost(context) {
  const rawSecret = context.env?.STRIPE_SECRET_KEY;
  const secretKey = typeof rawSecret === 'string' ? rawSecret.trim() : '';

  if (!secretKey || secretKey.startsWith('pk_')) {
    return jsonResponse({ error: 'Stripe is not configured on this server.' }, 500);
  }

  let body = {};
  try {
    const rawBody = await context.request.text();
    if (rawBody.trim().length > 0) {
      const parsed = JSON.parse(rawBody);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        return jsonResponse({ error: 'Invalid JSON request body.' }, 400);
      }
      body = parsed;
    }
  } catch {
    return jsonResponse({ error: 'Invalid JSON request body.' }, 400);
  }

  const origin = new URL(context.request.url).origin;
  const defaultSuccessUrl = `${origin}/?session_id={CHECKOUT_SESSION_ID}`;
  const defaultCancelUrl = `${origin}/`;

  const successUrl = isAllowedRedirectUrl(body.success_url, origin)
    ? body.success_url.trim()
    : defaultSuccessUrl;
  const cancelUrl = isAllowedRedirectUrl(body.cancel_url, origin)
    ? body.cancel_url.trim()
    : defaultCancelUrl;

  const params = new URLSearchParams();
  params.set('mode', 'payment');
  params.set('success_url', successUrl);
  params.set('cancel_url', cancelUrl);
  params.set('line_items[0][price_data][currency]', 'usd');
  params.set('line_items[0][price_data][unit_amount]', '499');
  params.set(
    'line_items[0][price_data][product_data][name]',
    'Silent Vault — Season 1 Full Access (Ep 4–10)'
  );
  params.set(
    'line_items[0][price_data][product_data][description]',
    'Unlock all Season 1 episodes (Ep 4–10) of Silent Vault in 9:16 vertical cinema.'
  );
  params.set('line_items[0][quantity]', '1');
  params.set('metadata[series]', 'Silent Vault');
  params.set('metadata[unlock_scope]', 'ep04-ep10');

  if (body.episode !== undefined) {
    if (
      typeof body.episode !== 'string' ||
      !/^(ep(0[1-9]|10)|series|season1)$/.test(body.episode.trim())
    ) {
      return jsonResponse({ error: 'Invalid episode parameter.' }, 400);
    }
    params.set('metadata[episode]', body.episode.trim());
  }

  try {
    const stripeResponse = await fetch('https://api.stripe.com/v1/checkout/sessions', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${secretKey}`,
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: params.toString(),
    });

    let stripeData = {};
    let jsonOk = true;
    try {
      stripeData = await stripeResponse.json();
    } catch {
      jsonOk = false;
      stripeData = {};
    }

    if (!stripeResponse.ok) {
      const safeError =
        (typeof stripeData?.error?.message === 'string' && stripeData.error.message) ||
        'Unable to create Stripe checkout session.';
      const status =
        stripeResponse.status >= 400 && stripeResponse.status < 600
          ? stripeResponse.status
          : 502;
      return jsonResponse({ error: safeError }, status);
    }

    if (
      !jsonOk ||
      !stripeData ||
      typeof stripeData !== 'object' ||
      typeof stripeData.id !== 'string' ||
      !stripeData.id ||
      typeof stripeData.url !== 'string' ||
      !stripeData.url
    ) {
      return jsonResponse({ error: 'Invalid response from Stripe API.' }, 502);
    }

    return jsonResponse(
      {
        id: stripeData.id,
        url: stripeData.url,
      },
      200
    );
  } catch {
    return jsonResponse({ error: 'Failed to communicate with Stripe API.' }, 502);
  }
}
