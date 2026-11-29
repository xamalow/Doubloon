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

    const parse = (msg: MessageEvent) => {
      try {
        const e = JSON.parse(msg.data) as AppEvent;
        if (typeof e.payload === "string") e.payload = JSON.parse(e.payload);
        push(e);
      } catch {
        // ignore malformed lines
      }
    };

    // The mock relay: the browser's own reconnection is enough.
    if (USE_MOCKS) {
      const es = new EventSource(`${MOCK_RELAY}/stream`);
      es.onopen = () => setConnected(true);
      es.onerror = () => setConnected(false);
      es.onmessage = parse;
      return () => es.close();
    }

    // Behind the public demo's proxy (/gw), the event stream is held back on the way: read the events by polling
    // instead (every 1.2 s, only what is new), checking now and then that the last event seen is still there
    // (a demo reset starts the ids again at 1).
    if (GATEWAY_URL.startsWith("/")) {
      let stopped = false;
      let cursor = afterId ?? -1; // -1: start after the newest stored event
      let lastTs = "";
      let polls = 0;
      let timer: ReturnType<typeof setTimeout> | undefined;
      const list = (after: number, limit: number) => fetch(`${GATEWAY_URL}/events?after_id=${after}&limit=${limit}`).then((r) => (r.ok ? (r.json() as Promise<AppEvent[]>) : Promise.reject(r.status)));
      const tick = async () => {
        try {
          if (cursor < 0) {
            const all = await list(0, 2000);
            cursor = all.length ? Number(all[all.length - 1].event_id) : 0;
            lastTs = all.at(-1)?.ts ?? "";
          } else {
            if (cursor > 0 && ++polls % 8 === 0) {
              const check = await list(cursor - 1, 1);
              if (!check.length || Number(check[0].event_id) !== cursor || check[0].ts !== lastTs) {
                cursor = 0;
                lastTs = "";
                setEvents([]);
              }
            }
            const rows = await list(cursor, 500);
            for (const e of rows) {
              if (typeof e.payload === "string") e.payload = JSON.parse(e.payload);
              push(e);
              cursor = Number(e.event_id);
              lastTs = e.ts;
            }
          }
          setConnected(true);
        } catch {
          setConnected(false);
        }
        if (!stopped) timer = setTimeout(tick, 1200);
      };
      void tick();
      return () => {
        stopped = true;
        clearTimeout(timer);
      };
    }

    // The gateway: reconnect ourselves, so a demo reset (fresh database, event ids starting again at 1) is noticed
    // instead of waiting forever after the old last id. If the last event seen is gone (or its id now holds another
    // event), the screen starts again from the new history.
    let es: EventSource | null = null;
    let stopped = false;
    let lastId = 0;
    let lastTs = "";
    let retry: ReturnType<typeof setTimeout> | undefined;
    const open = (after: number | undefined) => {
      es = new EventSource(`${GATEWAY_URL}/events/stream${after !== undefined ? `?after_id=${after}` : ""}`);
      es.onopen = () => setConnected(true);
      es.onmessage = (msg) => {
        const id = Number(msg.lastEventId);
        if (id > lastId) {
          lastId = id;
          try {
            lastTs = (JSON.parse(msg.data) as AppEvent).ts;
          } catch {
            // keeps the previous one
          }
        }
        parse(msg);
      };
      es.onerror = () => {
        setConnected(false);
        es?.close();
        retry = setTimeout(reconnect, 1500);
      };
    };
    const reconnect = async () => {
      if (stopped) return;
      try {
        const rows = (await fetch(`${GATEWAY_URL}/events?after_id=0&limit=2000`).then((r) => r.json())) as AppEvent[];
        // Reset if the last event seen is no longer there, or another event now has its id.
        const same = rows.find((r) => Number(r.event_id) === lastId);
        if (lastId && (!same || same.ts !== lastTs)) {
          lastId = 0;
          lastTs = "";
          setEvents([]);
          open(0);
          return;
        }
        open(lastId || afterId);
      } catch {
        retry = setTimeout(reconnect, 2000); // the gateway is still restarting
      }
    };
    open(afterId);
    return () => {
      stopped = true;
      clearTimeout(retry);
      es?.close();
    };
    // onEvent is intentionally read once per mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { events, connected, clear: () => setEvents([]) };
}
