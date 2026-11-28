// Mock relay event stream (Server-Sent Events): the mock events of this server, the same format as the
// gateway's GET /events/stream. Replays the history first, then streams new events.
import { USE_MOCKS } from "@/lib/config";
import { mockHistory, subscribeMock } from "@/lib/mockBus";
import type { AppEvent } from "@/lib/types";

export const dynamic = "force-dynamic";

export function GET(req: Request) {
  if (!USE_MOCKS) return new Response("the mock relay only runs in mock mode", { status: 404 });
  const enc = new TextEncoder();
  let stop = () => {};
  const stream = new ReadableStream({
    start(controller) {
      const send = (e: AppEvent) => controller.enqueue(enc.encode(`data: ${JSON.stringify(e)}\n\n`));
      mockHistory().forEach(send);
      const unsubscribe = subscribeMock(send);
      const ping = setInterval(() => controller.enqueue(enc.encode(": ping\n\n")), 15000);
      stop = () => {
        unsubscribe();
        clearInterval(ping);
      };
      req.signal.addEventListener("abort", () => {
        stop();
        try {
          controller.close();
        } catch {
          // already closed
        }
      });
    },
    cancel() {
      stop();
    },
  });
  return new Response(stream, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-transform", Connection: "keep-alive", "Access-Control-Allow-Origin": "*" },
  });
}
