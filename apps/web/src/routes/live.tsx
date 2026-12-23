import { Activity, Pause, Play, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { formatDateTime } from "../lib/format";
import { liveEventSchema, SSE_EVENT_NAMES, type LiveEvent } from "../lib/stream";

const MAX_EVENTS = 200;

const STREAM_TONE: Record<string, BadgeTone> = {
  access: "info",
  governance: "inferred",
  decision: "verified",
};

type ConnectionState = "connecting" | "live" | "reconnecting";

function EventRow({ event }: { event: LiveEvent }) {
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b border-hairline px-3 py-2 text-[13px] last:border-b-0">
      <span className="font-mono text-xs text-muted tabular-nums">#{event.global_seq}</span>
      <Badge tone={STREAM_TONE[event.stream_id] ?? "neutral"}>{event.stream_id}</Badge>
      <span className="font-mono text-xs text-ink">{event.event_type}</span>
      {typeof event.decision?.["id"] === "string" ? (
        <span className="font-mono text-xs text-muted">{event.decision["id"]}</span>
      ) : null}
      <span className="ml-auto text-xs text-muted" title={event.occurred_at}>
        {formatDateTime(event.occurred_at)}
      </span>
    </li>
  );
}

export function LiveTailPage() {
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [pending, setPending] = useState<LiveEvent[]>([]);
  const [paused, setPaused] = useState(false);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [lastId, setLastId] = useState(0);
  const pausedRef = useRef(false);
  const seenRef = useRef(new Set<string>());
  const lastIdRef = useRef(0);

  useEffect(() => {
    const source = new EventSource(`/v1/stream?after=${lastIdRef.current}`);
    source.onopen = () => setConnection("live");
    source.onerror = () => setConnection("reconnecting");
    const listeners: Array<[string, (event: Event) => void]> = [];
    for (const name of SSE_EVENT_NAMES) {
      const listener = (event: Event) => {
        const message = event as MessageEvent<string>;
        let raw: unknown;
        try {
          raw = JSON.parse(message.data);
        } catch {
          return;
        }
        const parsed = liveEventSchema.safeParse(raw);
        if (!parsed.success) {
          return;
        }
        const data = parsed.data;
        lastIdRef.current = Math.max(lastIdRef.current, data.global_seq);
        setLastId(lastIdRef.current);
        if (seenRef.current.has(data.event_id)) {
          return;
        }
        seenRef.current.add(data.event_id);
        if (pausedRef.current) {
          setPending((previous) => [data, ...previous].slice(0, MAX_EVENTS));
        } else {
          setEvents((previous) => [data, ...previous].slice(0, MAX_EVENTS));
        }
      };
      source.addEventListener(name, listener);
      listeners.push([name, listener]);
    }
    return () => {
      for (const [name, listener] of listeners) {
        source.removeEventListener(name, listener);
      }
      source.close();
    };
  }, []);

  function togglePause() {
    if (paused) {
      setEvents((previous) => [...pending, ...previous].slice(0, MAX_EVENTS));
      setPending([]);
      pausedRef.current = false;
      setPaused(false);
    } else {
      pausedRef.current = true;
      setPaused(true);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Evidence"
        title="Live tail"
        description="Follow redacted ledger events as they are committed. The stream replays from your cursor after a reconnect and only sends projection metadata, never payload plaintext."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={togglePause}>
              {paused ? (
                <Play className="size-4" aria-hidden="true" />
              ) : (
                <Pause className="size-4" aria-hidden="true" />
              )}
              {paused ? "Resume live" : "Pause"}
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                setEvents([]);
                setPending([]);
              }}
              disabled={events.length === 0 && pending.length === 0}
            >
              <Trash2 className="size-4" aria-hidden="true" />
              Clear
            </Button>
          </div>
        }
      />

      <div className="flex flex-wrap items-center gap-3 text-[13px]">
        <span className="inline-flex items-center gap-1.5">
          <span
            className={
              connection === "live"
                ? "size-2 rounded-full bg-verified"
                : "size-2 rounded-full bg-warning"
            }
            aria-hidden="true"
          />
          <span className="text-ink">
            {connection === "live"
              ? "Connected"
              : connection === "connecting"
                ? "Connecting…"
                : "Reconnecting…"}
          </span>
        </span>
        <span className="text-muted">Last event #{lastId}</span>
        {paused ? (
          <button
            type="button"
            onClick={togglePause}
            className="vl-transition inline-flex items-center gap-1.5 rounded-full border border-verdict/30 bg-verdict-bg px-3 py-0.5 text-xs font-medium text-verdict hover:opacity-80"
          >
            <Activity className="size-3" aria-hidden="true" />
            {pending.length} new {paused ? "· click to resume" : ""}
          </button>
        ) : null}
      </div>

      {events.length === 0 ? (
        <EmptyState
          icon={<Activity className="size-5" />}
          title="Waiting for events"
          description="New decisions, policy evaluations, approvals and governance events appear here as they are committed. Ingest an event to see it live."
        />
      ) : (
        <ul
          aria-label="Live ledger events"
          aria-live={paused ? "off" : "polite"}
          className="rounded-lg border border-hairline bg-surface shadow-elev-1"
        >
          {events.map((event) => (
            <EventRow key={event.event_id} event={event} />
          ))}
        </ul>
      )}
    </div>
  );
}
