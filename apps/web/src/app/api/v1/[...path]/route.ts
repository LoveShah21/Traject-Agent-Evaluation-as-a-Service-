import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, verifySessionToken } from "@/lib/session";

const UPSTREAM_BASE = (
  process.env.API_INTERNAL_URL ||
  process.env.API_BASE_URL ||
  "http://api:8000"
).replace(/\/+$/, "");

const SERVER_API_KEY = process.env.TRAJECT_WEB_API_KEY || "traject_dev_engineer_key";

const ALLOWED_METHODS = new Set(["GET", "POST", "PATCH", "DELETE"]);
const ALLOWED_PATH_PREFIXES = new Set([
  "projects",
  "agents",
  "traces",
  "sessions",
  "datasets",
  "dataset-versions",
  "evaluators",
  "evaluation-runs",
  "runs",
  "regressions",
  "score-history",
  "comparisons",
  "reports",
  "alerts",
  "webhooks",
  "schedules",
]);

function isAllowedPath(segments: string[]): boolean {
  if (!segments || segments.length === 0) return false;
  if (segments.some((s) => !s || s === "." || s === ".." || s.includes("\\"))) {
    return false;
  }
  return ALLOWED_PATH_PREFIXES.has(segments[0]);
}

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  if (!ALLOWED_METHODS.has(req.method.toUpperCase())) {
    return NextResponse.json({ detail: "Method not allowed" }, { status: 405 });
  }

  const sessionToken = req.cookies.get(SESSION_COOKIE_NAME)?.value;
  if (!verifySessionToken(sessionToken)) {
    return NextResponse.json({ detail: "Authentication required" }, { status: 401 });
  }

  const { path } = await context.params;
  if (!isAllowedPath(path)) {
    return NextResponse.json({ detail: "Path not allowed" }, { status: 403 });
  }

  const subPath = path.join("/");
  const search = req.nextUrl.search || "";
  const upstreamUrl = `${UPSTREAM_BASE}/api/v1/${subPath}${search}`;

  const headers = new Headers();
  const contentType = req.headers.get("content-type");
  if (contentType) {
    headers.set("content-type", contentType);
  }
  const accept = req.headers.get("accept");
  if (accept) {
    headers.set("accept", accept);
  }
  if (SERVER_API_KEY) {
    headers.set("authorization", `Bearer ${SERVER_API_KEY}`);
  }

  const init: RequestInit = {
    method: req.method,
    headers,
    cache: "no-store",
  };

  if (req.method !== "GET" && req.method !== "HEAD") {
    init.body = await req.arrayBuffer();
  }

  try {
    const upstreamRes = await fetch(upstreamUrl, init);
    const body = await upstreamRes.arrayBuffer();
    const resHeaders = new Headers();
    const resContentType = upstreamRes.headers.get("content-type");
    if (resContentType) {
      resHeaders.set("content-type", resContentType);
    }
    return new NextResponse(body, {
      status: upstreamRes.status,
      headers: resHeaders,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Upstream proxy error";
    return NextResponse.json({ detail: message }, { status: 502 });
  }
}

export async function GET(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function POST(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function PATCH(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}

export async function DELETE(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, context);
}
