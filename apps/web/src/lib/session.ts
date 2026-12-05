import { createHmac, timingSafeEqual } from "crypto";

const SESSION_SECRET =
  process.env.TRAJECT_WEB_SESSION_SECRET ||
  process.env.TRAJECT_WEB_API_KEY ||
  "traject_dev_session_secret";

export const SESSION_COOKIE_NAME = "traject_session";

export function signSessionToken(subject: string): string {
  const payload = Buffer.from(
    JSON.stringify({ sub: subject, iat: Math.floor(Date.now() / 1000) }),
    "utf-8",
  ).toString("base64url");
  const sig = createHmac("sha256", SESSION_SECRET).update(payload).digest("base64url");
  return `${payload}.${sig}`;
}

export function verifySessionToken(token: string | undefined | null): boolean {
  if (!token || !token.includes(".")) return false;
  const [payload, sig] = token.split(".", 2);
  if (!payload || !sig) return false;
  const expected = createHmac("sha256", SESSION_SECRET).update(payload).digest("base64url");
  const a = Buffer.from(sig);
  const b = Buffer.from(expected);
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}
