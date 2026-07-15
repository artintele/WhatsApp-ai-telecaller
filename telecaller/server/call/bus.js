// A tiny global event bus so the dashboard (via SSE) can watch live
// call events: transcripts, status, errors. Single-tenant demo scope.
import { EventEmitter } from "node:events";

export const callBus = new EventEmitter();
callBus.setMaxListeners(50);

/**
 * @param {'user'|'agent'|'system'} who
 * @param {string} [call]  streamSid/callSid — lets dashboards separate
 *   concurrent calls instead of interleaving them into one feed.
 */
export function emitTranscript(who, text, call) {
  callBus.emit("event", { type: "transcript", who, text, ...(call ? { call } : {}), ts: Date.now() });
}

export function emitStatus(status, detail, call) {
  callBus.emit("event", { type: "status", status, detail, ...(call ? { call } : {}), ts: Date.now() });
}
