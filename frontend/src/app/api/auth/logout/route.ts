import { NextResponse } from "next/server";
import { ACCESS_COOKIE, REFRESH_COOKIE } from "@/lib/server-auth";

/** POST /api/auth/logout — clears both session cookies. */
export async function POST() {
  const response = NextResponse.json({ ok: true });
  response.cookies.set(ACCESS_COOKIE, "", { path: "/", maxAge: 0 });
  response.cookies.set(REFRESH_COOKIE, "", {
    path: "/api/auth/refresh",
    maxAge: 0,
  });
  return response;
}
