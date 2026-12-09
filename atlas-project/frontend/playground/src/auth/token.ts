// Both credentials live only in this module's JavaScript memory.
// A page refresh intentionally clears them; no localStorage/sessionStorage.
type TokenPair = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  refresh_expires_in: number;
  username: string;
};

let accessToken: string | null = null;
let refreshToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;

export function setTokens(pair: Pick<TokenPair, "access_token" | "refresh_token"> | null): void {
  accessToken = pair?.access_token ?? null;
  refreshToken = pair?.refresh_token ?? null;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function clearTokens(): void {
  accessToken = null;
  refreshToken = null;
}

function notifyExpired(): void {
  clearTokens();
  if (typeof window !== "undefined") window.dispatchEvent(new Event("auth:expired"));
}

async function rotateTokens(): Promise<boolean> {
  if (!refreshToken) return false;
  if (refreshInFlight) return refreshInFlight;

  const tokenBeingUsed = refreshToken;
  refreshInFlight = (async () => {
    try {
      const response = await fetch("/api/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: tokenBeingUsed }),
      });
      if (!response.ok) return false;
      const pair = (await response.json()) as TokenPair;
      // Do not overwrite a newer login/logout that happened during this request.
      if (refreshToken !== tokenBeingUsed) return accessToken !== null;
      setTokens(pair);
      window.dispatchEvent(new Event("auth:tokens-updated"));
      return true;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

function isAuthEndpoint(input: RequestInfo | URL): boolean {
  const url = typeof input === "string" ? input : input instanceof URL ? input.pathname : input.url;
  return url.includes("/auth/login") || url.includes("/auth/refresh");
}

async function sendWithCurrentToken(input: RequestInfo | URL, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  return fetch(input, { ...init, headers });
}

export async function authorizedFetch(
  input: RequestInfo | URL,
  init: RequestInit = {},
): Promise<Response> {
  const tokenUsedForRequest = accessToken;
  const firstResponse = await sendWithCurrentToken(input, init);
  if (firstResponse.status !== 401 || isAuthEndpoint(input)) return firstResponse;

  // Another request may already have rotated the token while this request was in flight.
  if (accessToken && accessToken !== tokenUsedForRequest) {
    return sendWithCurrentToken(input, init);
  }

  const refreshed = await rotateTokens();
  if (!refreshed) {
    notifyExpired();
    return firstResponse;
  }

  // Retry exactly once. A second 401 is returned to the caller and clears the session.
  const retryResponse = await sendWithCurrentToken(input, init);
  if (retryResponse.status === 401) notifyExpired();
  return retryResponse;
}
