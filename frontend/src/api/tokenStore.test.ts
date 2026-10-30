import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  accessTokenExpired,
  clearTokens,
  decodeJwtExpiry,
  getAccessToken,
  getRefreshToken,
  getTenantId,
  getTokens,
  resetStoreForTests,
  SESSION_EXPIRED_EVENT,
  setTenantId,
  setTokens,
  emitSessionExpired,
} from "@/api/tokenStore";

function makeJwt(expSeconds: number): string {
  const payload = window
    .btoa(JSON.stringify({ exp: expSeconds }))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
  return `header.${payload}.signature`;
}

describe("tokenStore", () => {
  beforeEach(() => {
    resetStoreForTests();
    window.localStorage.clear();
  });

  it("tracks token expiry and clears the session", () => {
    setTokens("access-token", "refresh-token", 3600);

    // Tokens live in HttpOnly cookies; the store only exposes a sentinel.
    expect(getAccessToken()).toBe("cookie");
    expect(getRefreshToken()).toBe("cookie");
    expect(getTokens()?.expiresAt).toBeGreaterThan(Date.now());

    clearTokens();
    expect(getAccessToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
    expect(window.localStorage.getItem("ofme.access_token")).toBeNull();
    expect(window.localStorage.getItem("ofme.access_expires_at")).toBeNull();
  });

  it("rehydrates the expiry from localStorage after the memory cache is dropped", () => {
    setTokens("access-token", "refresh-token", 3600);
    resetStoreForTests();

    expect(getTokens()).toEqual(
      expect.objectContaining({ accessToken: "cookie", refreshToken: "cookie" }),
    );
    expect(getTokens()?.expiresAt).toBeGreaterThan(Date.now());
  });

  it("stores and clears the tenant override", () => {
    setTenantId("tenant-1");
    expect(getTenantId()).toBe("tenant-1");
    setTenantId(null);
    expect(getTenantId()).toBeNull();
  });

  it("enforces the expiry leeway", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T00:00:00Z"));
    setTokens("access-token", "refresh-token", 60);

    expect(accessTokenExpired(30)).toBe(false);

    vi.advanceTimersByTime(31_000);
    expect(accessTokenExpired(30)).toBe(true);

    vi.useRealTimers();
  });

  it("decodes JWT expiry values defensively", () => {
    expect(decodeJwtExpiry(makeJwt(1_700_000_000))).toBe(1_700_000_000_000);
    expect(decodeJwtExpiry("not-a-jwt")).toBe(0);
    expect(decodeJwtExpiry("")).toBe(0);
  });

  it("emits a session-expired event", () => {
    const listener = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, listener);

    emitSessionExpired();
    expect(listener).toHaveBeenCalledTimes(1);

    window.removeEventListener(SESSION_EXPIRED_EVENT, listener);
  });
});
