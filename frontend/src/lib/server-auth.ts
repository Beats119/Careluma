/**
 * Server-only auth helpers for the Next.js route handlers.
 *
 * Session design (documented in docs/decisions.md DV-28): the
 * FastAPI access token (15 min) and refresh token (7 days) live in
 * httpOnly, SameSite=Lax cookies — never in localStorage, never in
 * JavaScript at all, so a third-party script cannot steal them.
 * The refresh cookie is scoped to /api/auth/refresh so it is not
 * sent on every proxied API call. The browser only ever talks to
 * same-origin /api/* routes; those proxy to FastAPI with the
 * Bearer token attached server-side.
 */
import { cookies } from "next/headers";

export const BACKEND_URL =
  process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

export const ACCESS_COOKIE = "access_token";
export const REFRESH_COOKIE = "refresh_token";
export const ACCESS_MAX_AGE = 15 * 60; // 15 minutes, matches the backend
export const REFRESH_MAX_AGE = 7 * 24 * 60 * 60; // 7 days

export function cookieOptions(maxAge: number, path = "/") {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    path,
    maxAge,
  };
}

/** Ask FastAPI for a fresh access token using the refresh cookie.
 * Returns the new token, or null when the refresh fails (expired,
 * revoked, or the account was deactivated). */
export async function refreshAccessToken(): Promise<string | null> {
  const jar = await cookies();
  const refresh = jar.get(REFRESH_COOKIE)?.value;
  if (!refresh) return null;
  try {
    const res = await fetch(`${BACKEND_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = await res.json();
    return typeof data?.access_token === "string"
      ? data.access_token
      : null;
  } catch {
    return null;
  }
}
