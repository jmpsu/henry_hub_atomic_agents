const PROXY_PREFIXES = ["/api/", "/healthz", "/favicon.ico"];

function isProxyPath(pathname) {
  return PROXY_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(prefix));
}

async function proxy(request, env) {
  const origin = env.LNG_ORIGIN;
  if (!origin) {
    return Response.json(
      {
        error: "ACCESS_CONSTRAINT",
        detail: "LNG_ORIGIN is not configured for this Worker deployment."
      },
      { status: 503 }
    );
  }
  const target = new URL(request.url);
  const base = new URL(origin);
  target.protocol = base.protocol;
  target.host = base.host;
  target.pathname = new URL(request.url).pathname;
  const headers = new Headers(request.headers);
  headers.set("X-Forwarded-Host", new URL(request.url).host);
  headers.set("X-Forwarded-Proto", new URL(request.url).protocol.replace(":", ""));
  const init = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: AbortSignal.timeout(30000)
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
    init.duplex = "half";
  }
  const upstream = await fetch(target.toString(), init);
  const responseHeaders = new Headers(upstream.headers);
  responseHeaders.set("Cache-Control", upstream.headers.get("Cache-Control") || "no-store");
  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/static/")) {
      const assetUrl = new URL(request.url);
      assetUrl.pathname = url.pathname.slice("/static".length);
      return env.ASSETS.fetch(new Request(assetUrl.toString(), request));
    }
    if (isProxyPath(url.pathname)) {
      return proxy(request, env);
    }
    return env.ASSETS.fetch(request);
  }
};
