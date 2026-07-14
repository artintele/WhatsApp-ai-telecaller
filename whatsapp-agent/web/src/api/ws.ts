import type { WsEvent } from "./types";

// Connects to the operator live-update stream. Same-origin (dev proxy forwards
// the upgrade to the API), so the session cookie authenticates the handshake.
export function connectUpdates(onEvent: (e: WsEvent) => void): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/api/ws`);
  ws.onmessage = (ev) => {
    try {
      onEvent(JSON.parse(ev.data) as WsEvent);
    } catch {
      /* ignore malformed frames */
    }
  };
  return ws;
}
