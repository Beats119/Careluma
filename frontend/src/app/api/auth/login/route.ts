import { NextResponse } from "next/server";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  BACKEND_URL,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE,
  cookieOptions,
} from "@/lib/server-auth";

/** POST /api/auth/login — proxies to FastAPI and sets the session
 * cookies. The tokens never reach the browser's JavaScript. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json(
      { detail: "Request body must be valid JSON." },
      { status: 400 },
    );
  }
  const { email, password } = body as { email?: unknown; password?: unknown };
  if (typeof email !== "string" || typeof password !== "string") {
    return NextResponse.json(
      { detail: "Email and password are required." },
      { status: 400 },
    );
  }
  let res: Response;
  try {
    res = await fetch(`${BACKEND_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { detail: "The clinic server is unreachable. Try again shortly." },
      { status: 502 },
    );
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    return NextResponse.json(
      { detail: data?.detail ?? "Invalid email or password." },
      { status: res.status },
    );
  }
  const response = NextResponse.json({
    role: data.role,
    clinic_id: data.clinic_id,
  });
  response.cookies.set(
    ACCESS_COOKIE,
    data.access_token,
    cookieOptions(ACCESS_MAX_AGE),
  );
  response.cookies.set(
    REFRESH_COOKIE,
    data.refresh_token,
    cookieOptions(REFRESH_MAX_AGE, "/api/auth/refresh"),
  );
  return response;
}
