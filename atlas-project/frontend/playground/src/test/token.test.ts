import { afterEach, describe, expect, it, vi } from "vitest";
import {
  authorizedFetch,
  clearTokens,
  getAccessToken,
  setTokens,
} from "../auth/token";

function tokenPair(accessToken: string, refreshToken: string) {
  return {
    access_token: accessToken,
    refresh_token: refreshToken,
    expires_in: 300,
    refresh_expires_in: 600,
    username: "test-user",
  };
}

afterEach(() => {
  clearTokens();
  vi.unstubAllGlobals();
});

describe("in-memory auth tokens", () => {
  it("sets, replaces, and clears tokens", () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    expect(getAccessToken()).toBe("access-1");

    setTokens(tokenPair("access-2", "refresh-2"));
    expect(getAccessToken()).toBe("access-2");

    clearTokens();
    expect(getAccessToken()).toBeNull();
    setTokens(null);
    expect(getAccessToken()).toBeNull();
  });

  it("sends the current bearer token", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const fetchMock = vi.fn().mockResolvedValue(new Response("ok"));
    vi.stubGlobal("fetch", fetchMock);

    await authorizedFetch("/api/private");

    expect(fetchMock).toHaveBeenCalledWith("/api/private", {
      headers: new Headers({ Authorization: "Bearer access-1" }),
    });
  });

  it("handles URL and Request inputs without adding an absent token", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    await authorizedFetch(new URL("https://atlas.test/api/auth/refresh"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][1]?.headers).toEqual(new Headers());

    const expired = vi.fn();
    window.addEventListener("auth:expired", expired);
    await authorizedFetch(new Request("https://atlas.test/api/private"));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener("auth:expired", expired);
  });

  it("returns an auth endpoint 401 without attempting refresh", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    const response = await authorizedFetch("/api/auth/login");

    expect(response.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("expires the session when a protected request has no refresh token", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    setTokens(null);
    const expired = vi.fn();
    window.addEventListener("auth:expired", expired);
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    const response = await authorizedFetch("/api/private");

    expect(response.status).toBe(401);
    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener("auth:expired", expired);
  });

  it("refreshes once and retries with the new access token", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const updated = vi.fn();
    window.addEventListener("auth:tokens-updated", updated);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(Response.json(tokenPair("access-2", "refresh-2")))
      .mockResolvedValueOnce(new Response("ok"));
    vi.stubGlobal("fetch", fetchMock);

    const response = await authorizedFetch("/api/private");

    expect(response.status).toBe(200);
    expect(getAccessToken()).toBe("access-2");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][1]).toMatchObject({
      method: "POST",
      body: JSON.stringify({ refresh_token: "refresh-1" }),
    });
    expect(fetchMock.mock.calls[2][1]?.headers).toEqual(
      new Headers({ Authorization: "Bearer access-2" }),
    );
    expect(updated).toHaveBeenCalledOnce();
    window.removeEventListener("auth:tokens-updated", updated);
  });

  it("expires the session when refresh fails", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const expired = vi.fn();
    window.addEventListener("auth:expired", expired);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response(null, { status: 403 }));
    vi.stubGlobal("fetch", fetchMock);

    await authorizedFetch("/api/private");

    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    window.removeEventListener("auth:expired", expired);
  });

  it("expires the session when the retried request is still unauthorized", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const expired = vi.fn();
    window.addEventListener("auth:expired", expired);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(Response.json(tokenPair("access-2", "refresh-2")))
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    const response = await authorizedFetch("/api/private");

    expect(response.status).toBe(401);
    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener("auth:expired", expired);
  });

  it("returns the original response and expires the session if refresh throws", async () => {
    setTokens(tokenPair("access-1", "refresh-1"));
    const expired = vi.fn();
    window.addEventListener("auth:expired", expired);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockRejectedValueOnce(new Error("network error"));
    vi.stubGlobal("fetch", fetchMock);

    const response = await authorizedFetch("/api/private");

    expect(response.status).toBe(401);
    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener("auth:expired", expired);
  });
});
