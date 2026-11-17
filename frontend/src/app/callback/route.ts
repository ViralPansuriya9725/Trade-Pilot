import { NextRequest, NextResponse } from "next/server";

// Upstox sends the browser here (the redirect URI registered in your Upstox app)
// with ?code=...; hand it to the backend, which saves the login and returns to the dashboard.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const code = req.nextUrl.searchParams.get("code");
  if (!code) {
    const err = req.nextUrl.searchParams.get("error") || "missing_code";
    return NextResponse.redirect(`http://localhost:3000/?upstox=error&reason=${encodeURIComponent(err)}`);
  }
  return NextResponse.redirect(`${API_BASE}/system/upstox/callback?code=${encodeURIComponent(code)}`);
}
