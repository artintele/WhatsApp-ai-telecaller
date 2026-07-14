import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { connectUpdates } from "../api/ws";
import type { WsEvent } from "../api/types";

type Listener = (e: WsEvent) => void;

interface WsState {
  live: boolean;
  lastType: string | null;
  subscribe: (fn: Listener) => () => void;
}

const WsCtx = createContext<WsState | undefined>(undefined);

export function WsProvider({ children }: { children: ReactNode }) {
  const [live, setLive] = useState(false);
  const [lastType, setLastType] = useState<string | null>(null);
  const listeners = useRef(new Set<Listener>());

  useEffect(() => {
    const ws = connectUpdates((e) => {
      if (e.type === "connected") setLive(true);
      else setLastType(e.type);
      listeners.current.forEach((fn) => fn(e));
    });
    ws.onopen = () => setLive(true);
    ws.onclose = () => setLive(false);
    return () => ws.close();
  }, []);

  const subscribe = (fn: Listener) => {
    listeners.current.add(fn);
    return () => listeners.current.delete(fn);
  };

  return <WsCtx.Provider value={{ live, lastType, subscribe }}>{children}</WsCtx.Provider>;
}

export function useWs(): WsState {
  const ctx = useContext(WsCtx);
  if (!ctx) throw new Error("useWs must be used within WsProvider");
  return ctx;
}

/** Subscribe to live events for the lifetime of a component. */
export function useWsEvent(handler: Listener, deps: unknown[] = []) {
  const { subscribe } = useWs();
  useEffect(() => subscribe(handler), deps); // eslint-disable-line react-hooks/exhaustive-deps
}
