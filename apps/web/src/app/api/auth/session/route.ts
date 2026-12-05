import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, signSessionToken, verifySessionToken } from "@/lib/session";

const DASHBOARD_PASSCODE = process.env.TRAJECT_DASHBOARD_PASSCODE || "traject-demo";

export async function GET(req: NextRequest): Promise<NextResponse> {
  const token = req.cookies.get(SESSION_COOKIE_NAME)?.value;
  if (!verifySessionToken(token)) {
    return NextResponse.json({ authenticated: false }, { status: 401 });
  }
  return NextResponse.json({ authenticated: true });
}

export async function POST(req: NextRequest): Promise<NextResponse> {
  let body: { passcode?: string } = {};
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON body" }, { status: 400 });
  }
  if (!body.passcode || body.passcode !== DASHBOARD_PASSCODE) {
    return NextResponse.json({ detail: "Invalid dashboard passcode" }, { status: 401 });
  }
  const token = signSessionToken("dashboard-user");
  const res = NextResponse.json({ authenticated: true });
  res.cookies.set(SESSION_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 12,
  });
  return res;
}

export async function DELETE(): Promise<NextResponse> {
  const res = NextResponse.json({ authenticated: false });
  res.cookies.set(SESSION_COOKIE_NAME, "", {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return res;
}
