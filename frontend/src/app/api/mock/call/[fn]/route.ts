// Mock relay (demo without a backend): runs one mock API call in this server, so the three demo apps
// share one mock state. Only answers when mocks are on, and only for the functions of client.RELAYED.
import { NextResponse } from "next/server";
import { RELAYED } from "@/lib/client";
import { USE_MOCKS } from "@/lib/config";

export const dynamic = "force-dynamic";

const CORS = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type" };

export function OPTIONS() {
  return new NextResponse(null, { headers: CORS });
}

export async function POST(req: Request, { params }: { params: Promise<{ fn: string }> }) {
  const { fn } = await params;
  if (!USE_MOCKS) return NextResponse.json({ error: "the mock relay only runs in mock mode" }, { status: 404, headers: CORS });
  const f = (RELAYED as Record<string, (...a: unknown[]) => Promise<unknown>>)[fn];
  if (!f || !Object.hasOwn(RELAYED, fn)) return NextResponse.json({ error: `unknown mock call ${fn}` }, { status: 404, headers: CORS });
  try {
    const { args = [] } = (await req.json().catch(() => ({}))) as { args?: unknown[] };
    const result = await f(...(Array.isArray(args) ? args : []));
    return NextResponse.json({ result: result ?? null }, { headers: CORS });
  } catch (e) {
    return NextResponse.json({ error: String(e instanceof Error ? e.message : e) }, { status: 400, headers: CORS });
  }
}
