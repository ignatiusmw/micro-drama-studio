const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
  'Access-Control-Max-Age': '86400',
};

const SESSION_ID_RE = /^cs_(test|live)_[A-Za-z0-9]{6,200}$/;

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

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: CORS_HEADERS,
  });
}

export async function onRequestGet(context) {
  const url = new URL(context.request.url);
  const allSessionIds = url.searchParams.getAll('session_id');
  const rawSessionId = allSessionIds.length === 1 ? allSessionIds[0] : '';
  const sessionId = typeof rawSessionId === 'string' ? rawSessionId.trim() : '';

  if (!sessionId || !SESSION_ID_RE.test(sessionId)) {
    return jsonResponse(
      { paid: false, error: 'Missing or invalid session_id.' },
      400
    );
  }

  const rawSecret = context.env?.STRIPE_SECRET_KEY;
  const secretKey = typeof rawSecret === 'string' ? rawSecret.trim() : '';

  if (!secretKey || secretKey.startsWith('pk_')) {
    return jsonResponse(
      { paid: false, error: 'Stripe is not configured on this server.' },
      500
    );
  }

  try {
    const stripeResponse = await fetch(
      `https://api.stripe.com/v1/checkout/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${secretKey}`,
        },
      }
    );

    let stripeData = {};
    let jsonOk = true;
    try {
      stripeData = await stripeResponse.json();
    } catch {
      jsonOk = false;
      stripeData = {};
    }

    if (
      stripeResponse.status === 404 ||
      stripeData?.error?.code === 'resource_missing'
    ) {
      return jsonResponse(
        { paid: false, error: 'Checkout session not found.' },
        404
      );
    }

    if (!stripeResponse.ok) {
      const safeError =
        (typeof stripeData?.error?.message === 'string' && stripeData.error.message) ||
        'Unable to verify checkout session.';
      const status =
        stripeResponse.status >= 400 && stripeResponse.status < 600
          ? stripeResponse.status
          : 502;
      return jsonResponse({ paid: false, error: safeError }, status);
    }

    if (!jsonOk || !stripeData || typeof stripeData !== 'object') {
      return jsonResponse(
        { paid: false, error: 'Invalid response from Stripe API.' },
        502
      );
    }

    if (stripeData.status === 'complete' && stripeData.payment_status === 'paid') {
      const meta = stripeData.metadata && typeof stripeData.metadata === 'object' ? stripeData.metadata : {};
      return jsonResponse(
        {
          paid: true,
          status: stripeData.status,
          payment_status: stripeData.payment_status,
          session_id: stripeData.id,
          tier: meta.tier || 'season_pass',
          series_slug: meta.series_slug || '',
          episode: meta.episode || '',
          unlock_scope: meta.unlock_scope || 'ep04-ep10',
          amount_total: stripeData.amount_total ?? null,
          currency: stripeData.currency || 'usd',
        },
        200
      );
    }

    return jsonResponse(
      {
        paid: false,
        status: stripeData.status,
        payment_status: stripeData.payment_status,
        session_id: stripeData.id,
        error: 'Payment not completed.',
      },
      200
    );
  } catch {
    return jsonResponse(
      { paid: false, error: 'Failed to communicate with Stripe API.' },
      502
    );
  }
}
