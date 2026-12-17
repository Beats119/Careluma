import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  BACKEND_URL,
  cookieOptions,
  refreshAccessToken,
} from "@/lib/server-auth";

/**
 * Same-origin proxy to FastAPI: /api/backend/<path> -> <BACKEND_URL>/<path>.
 * The browser never sees the backend URL or the access token; this
 * route attaches the Bearer token from the httpOnly cookie, and on
 * a 401 it refreshes the token once and retries. The backend stays
 * the source of truth for auth, tenancy and validation.
 */
async function proxy(
  req: Request,
  params: Promise<{ path: string[] }>,
): Promise<Response> {
  const { path } = await params;
  const target = `${BACKEND_URL}/${path.join("/")}`;
  const jar = await cookies();
  const method = req.method;
  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.text();

  const call = async (token?: string) => {
    const headers: Record<string, string> = {};
    const contentType = req.headers.get("content-type");
    if (contentType) headers["content-type"] = contentType;
    if (token) headers["authorization"] = `Bearer ${token}`;
    return fetch(target, {
      method,
      headers,
      body,
      cache: "no-store",
    });
  };

  let res: Response;
  try {
    res = await call(jar.get(ACCESS_COOKIE)?.value);
  } catch {
    return NextResponse.json(
      { detail: "The clinic server is unreachable. Try again shortly." },
      { status: 502 },
    );
  }
  let refreshed: string | null = null;
  if (res.status === 401) {
    refreshed = await refreshAccessToken();
    if (refreshed) {
      try {
        res = await call(refreshed);
      } catch {
        return NextResponse.json(
          { detail: "The clinic server is unreachable. Try again shortly." },
          { status: 502 },
        );
      }
    }
  }
  const text = await res.text();
  const response = new NextResponse(text, {
    status: res.status,
    headers: {
      "content-type":
        res.headers.get("content-type") ?? "application/json",
    },
  });
  if (refreshed) {
    response.cookies.set(
      ACCESS_COOKIE,
      refreshed,
      cookieOptions(ACCESS_MAX_AGE),
    );
  }
  return response;
}

export async function GET(
  req: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  return proxy(req, ctx.params);
}

export async function POST(
  req: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  return proxy(req, ctx.params);
}

export async function PATCH(
  req: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  return proxy(req, ctx.params);
}

export async function DELETE(
  req: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  return proxy(req, ctx.params);
}
