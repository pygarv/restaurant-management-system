import { useEffect, useRef } from "react";
import type { QueryClient } from "@tanstack/react-query";

/** Which cached queries to refresh when an event arrives on a channel. */
export function pathsForChannel(channel: string): string[] {
  const topic = channel.split(":").at(-1) ?? "";
  const map: Record<string, string[]> = {
    kitchen: ["/api/v1/kitchen/board", "/api/v1/orders"],
    floor: ["/api/v1/floor", "/api/v1/tables"],
    requests: ["/api/v1/requests", "/api/v1/floor"],
    orders: ["/api/v1/orders", "/api/v1/reports/dashboard", "/api/v1/kitchen/board"],
    billing: ["/api/v1/bills", "/api/v1/reports/dashboard", "/api/v1/floor"],
    alerts: ["/api/v1/reports/dashboard", "/api/v1/ingredients"],
    reservations: ["/api/v1/reservations", "/api/v1/floor"],
  };
  if (channel.startsWith("session:")) {
    return ["/api/v1/guest/orders", "/api/v1/guest/bill", "/api/v1/guest/requests"];
  }
  return map[topic] ?? [];
}

export function invalidatePaths(client: QueryClient, paths: string[]) {
  void client.invalidateQueries({
    predicate: (q) => typeof q.queryKey[1] === "string" && paths.some((p) => (q.queryKey[1] as string).startsWith(p)),
  });
}

export function socketUrl(base: string, token: string, channels: string[], after: number): string {
  const origin = base || globalThis.location?.origin || "";
  const url = new URL("/api/v1/ws", origin.replace(/^http/, "ws"));
  url.searchParams.set("token", token);
  channels.forEach((c) => url.searchParams.append("channel", c));
  if (after) url.searchParams.set("after", String(after));
  return url.toString();
}

/** Keeps a WebSocket open and refreshes the affected queries on every event. Reconnects with backoff. */
export function useRealtime(client: QueryClient, token: string | null, channels: string[], base = "") {
  const key = channels.join("|");
  const last = useRef(0);
  useEffect(() => {
    if (!token || channels.length === 0) return;
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 1000;
    let closed = false;
    const open = () => {
      socket = new WebSocket(socketUrl(base, token, channels, last.current));
      socket.onopen = () => {
        delay = 1000;
      };
      socket.onmessage = (m) => {
        const msg = JSON.parse(String(m.data)) as { type: string; channel: string; id: number };
        if (msg.id > last.current) last.current = msg.id;
        if (msg.type !== "ping") invalidatePaths(client, pathsForChannel(msg.channel));
      };
      socket.onclose = () => {
        if (closed) return;
        timer = setTimeout(open, delay);
        delay = Math.min(delay * 2, 30000);
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket?.close();
    };
    // channels are compared by value through key
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, token, key, base]);
}
