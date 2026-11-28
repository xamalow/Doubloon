"use client";

// Whether the seller company registered for Doubloon in this demo run. Kept in the browser under a key that
// changes with every launch of the demo apps (NEXT_PUBLIC_DEMO_RUN, set by scripts/demo-apps.mjs), so each launch
// starts at the registration moment.
import { useEffect, useState } from "react";

const KEY = `doubloon.registered${process.env.NEXT_PUBLIC_DEMO_RUN ? `.${process.env.NEXT_PUBLIC_DEMO_RUN}` : ""}`;

export function markRegistered() {
  try {
    localStorage.setItem(KEY, "1");
  } catch {
    // storage blocked: the registration shows again on the next page load
  }
}

// null until read in the browser.
export function useRegistered(): boolean | null {
  const [v, setV] = useState<boolean | null>(null);
  useEffect(() => {
    try {
      setV(localStorage.getItem(KEY) === "1");
    } catch {
      setV(false);
    }
  }, []);
  return v;
}
