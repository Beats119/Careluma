import { NextResponse } from "next/server";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  cookieOptions,
  refreshAccessToken,
} from "@/lib/server-auth";

/** POST /api/auth/refresh — rotates the access-token cookie using
 * the httpOnly refresh cookie. Called by the browser API client
 * after a 401, and by the backend proxy route. */
export async function POST() {
  const token = await refreshAccessToken();
  if (!token) {
    return NextResponse.json(
      { detail: "Session expired — please sign in again." },
      { status: 401 },
    );
  }
  const response = NextResponse.json({ ok: true });
  response.cookies.set(
    ACCESS_COOKIE,
    token,
    cookieOptions(ACCESS_MAX_AGE),
  );
  return response;
}
