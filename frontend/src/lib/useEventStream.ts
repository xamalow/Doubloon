"use client";

import { useEffect, useState } from "react";
import { GATEWAY_URL, MOCK_RELAY, USE_MOCKS } from "./config";
import { mockHistory, subscribeMock } from "./mockBus";
import type { AppEvent } from "./types";

// Subscribes to GET /events/stream (SSE) or to the in-browser mock bus.
// With afterId, the gateway first replays the stored events after that id, so leaving the page and coming
// back keeps the story on screen. Without it, only new events arrive.
export function useEventStream(onEvent?: (e: AppEvent) => void, afterId?: number) {
  // With a mock relay, events come from the relay server (shared by the three demo apps), not this tab.
  const local = USE_MOCKS && !MOCK_RELAY;
  const [events, setEvents] = useState<AppEvent[]>(() => (local ? mockHistory() : []));
  const [connected, setConnected] = useState(local);

  useEffect(() => {
    const push = (e: AppEvent) => {
      setEvents((prev) => (e.event_id && prev.some((p) => p.event_id === e.event_id) ? prev : [...prev, e]));
      onEvent?.(e);
    };

    if (local) return subscribeMock(push);

    const url = USE_MOCKS ? `${MOCK_RELAY}/stream` : `${GATEWAY_URL}/events/stream${afterId !== undefined ? `?after_id=${afterId}` : ""}`;
    const es = new EventSource(url);
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false); // EventSource reconnects by itself
    es.onmessage = (msg) => {
      try {
        const e = JSON.parse(msg.data) as AppEvent;
        if (typeof e.payload === "string") e.payload = JSON.parse(e.payload);
        push(e);
      } catch {
        // ignore malformed lines
      }
    };
    return () => es.close();
    // onEvent is intentionally read once per mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { events, connected, clear: () => setEvents([]) };
}
