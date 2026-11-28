// What a spending entry means on screen: only signed and settled payments are money spent; a payment the bank
// refused (limits, pause, compliance) is listed without an amount; the rest (waiting, failed) is not shown.
import type { SpendingEntry } from "./types";

export const paid = (s: SpendingEntry) => !s.status || s.status === "settled" || s.status === "signed";
export const refused = (s: SpendingEntry) => s.status === "blocked";
export const paidOrRefused = (s: SpendingEntry) => paid(s) || refused(s);
