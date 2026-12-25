import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Fingerprint, Landmark, ShieldCheck } from "lucide-react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { HashCopy } from "../components/ui/HashCopy";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList, SkeletonTable } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import { formatDateTime, formatRelative } from "../lib/format";
import { fetchCheckpoints, fetchLedgerStreams, fetchSigningKeys } from "../lib/ledger";
import { fetchVersion } from "../lib/version";

function QueryError({ title, error, onRetry }: { title: string; error: unknown; onRetry: () => void }) {
  return (
    <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      <div>
        <p className="font-medium text-ink">{title}</p>
        <p className="text-[13px] text-muted">
          {error instanceof ApiError || error instanceof Error ? error.message : "Unexpected error."}
          {error instanceof ApiError && error.requestId ? ` (request ${error.requestId})` : ""}
        </p>
        <div className="mt-2">
          <Button variant="secondary" size="sm" onClick={onRetry}>
            Retry
          </Button>
        </div>
      </div>
    </div>
  );
}

export function IntegrityPage() {
  const version = useQuery({
    queryKey: ["api", "version"],
    queryFn: ({ signal }) => fetchVersion(signal),
    retry: false,
    staleTime: 30_000,
  });
  const streams = useQuery({
    queryKey: ["ledger", "streams"],
    queryFn: ({ signal }) => fetchLedgerStreams(signal),
  });
  const checkpoints = useQuery({
    queryKey: ["checkpoints", undefined],
    queryFn: ({ signal }) => fetchCheckpoints(undefined, signal),
  });
  const keys = useQuery({
    queryKey: ["signing-keys"],
    queryFn: ({ signal }) => fetchSigningKeys(signal),
  });

  const streamItems = streams.data?.items ?? [];
  const pendingEvents = streamItems.reduce(
    (total, stream) => total + (stream.head_seq - stream.checkpointed_seq),
    0,
  );

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Ledger"
        title="Integrity"
        description="Signed checkpoint state, stream progress and trust anchors for this workspace. Verification is cryptographic; nothing here is estimated."
      />

      <section aria-label="Ledger status" className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1">
          <p className="flex items-center gap-1.5 text-xs font-medium text-muted">
            <ShieldCheck className="size-3.5" aria-hidden="true" /> API
          </p>
          {version.isPending ? (
            <p className="mt-1 text-sm text-muted">Checking…</p>
          ) : version.isError ? (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-warning-strong">
              <AlertTriangle className="size-4" aria-hidden="true" /> Unreachable
            </p>
          ) : (
            <p className="mt-1 text-sm text-ink">
              {version.data.service} {version.data.version}{" "}
              <span className="text-muted">({version.data.environment})</span>
            </p>
          )}
        </div>
        <div className="rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1">
          <p className="flex items-center gap-1.5 text-xs font-medium text-muted">
            <Landmark className="size-3.5" aria-hidden="true" /> Streams
          </p>
          <p className="mt-1 text-sm text-ink">
            {streams.isPending ? "…" : `${streamItems.length} stream(s)`}
            {streamItems.length > 0 ? (
              <span className="text-muted">
                {" "}
                · {streamItems.reduce((total, stream) => total + stream.event_count, 0)} events
              </span>
            ) : null}
          </p>
        </div>
        <div className="rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1">
          <p className="flex items-center gap-1.5 text-xs font-medium text-muted">
            <Fingerprint className="size-3.5" aria-hidden="true" /> Checkpoint lag
          </p>
          <p className="mt-1 text-sm text-ink">
            {streams.isPending
              ? "…"
              : pendingEvents === 0
                ? "Up to date"
                : `${pendingEvents} event(s) not yet checkpointed`}
          </p>
        </div>
      </section>

      {streams.isError ? (
        <QueryError
          title="Could not load ledger streams"
          error={streams.error}
          onRetry={() => void streams.refetch()}
        />
      ) : null}

      <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
        <h2 className="text-sm font-semibold text-ink">Streams</h2>
        {streams.isPending ? (
          <SkeletonTable label="Loading streams…" rows={3} />
        ) : streamItems.length === 0 ? (
          <p className="mt-2 text-[13px] text-muted">
            No ledger streams yet. Ingest events to start a chain.
          </p>
        ) : (
          <div role="region" aria-label="Ledger streams" tabIndex={0} className="vl-scrollbar mt-3 overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="text-xs text-muted">
                <tr className="border-b border-hairline">
                  <th className="py-1.5 pr-3 font-medium">Stream</th>
                  <th className="py-1.5 pr-3 font-medium">Events</th>
                  <th className="py-1.5 pr-3 font-medium">Head seq</th>
                  <th className="py-1.5 pr-3 font-medium">Checkpointed</th>
                  <th className="py-1.5 font-medium">Last event</th>
                </tr>
              </thead>
              <tbody>
                {streamItems.map((stream) => {
                  const lag = stream.head_seq - stream.checkpointed_seq;
                  return (
                    <tr key={stream.stream_id} className="border-b border-hairline last:border-0">
                      <td className="py-2 pr-3 font-mono text-xs text-ink">{stream.stream_id}</td>
                      <td className="py-2 pr-3">{stream.event_count}</td>
                      <td className="py-2 pr-3">{stream.head_seq}</td>
                      <td className="py-2 pr-3">
                        <span className="inline-flex items-center gap-1.5">
                          {lag === 0 ? (
                            <CheckCircle2 className="size-3.5 text-verified" aria-hidden="true" />
                          ) : (
                            <AlertTriangle className="size-3.5 text-warning" aria-hidden="true" />
                          )}
                          {stream.checkpointed_seq}
                          {lag > 0 ? <span className="text-muted">(+{lag})</span> : null}
                        </span>
                      </td>
                      <td className="py-2 text-muted">{formatRelative(stream.last_event_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
          <h2 className="text-sm font-semibold text-ink">Checkpoints</h2>
          {checkpoints.isPending ? (
            <div className="mt-3">
              <SkeletonList label="Loading checkpoints…" rows={2} />
            </div>
          ) : checkpoints.isError ? (
            <QueryError
              title="Could not load checkpoints"
              error={checkpoints.error}
              onRetry={() => void checkpoints.refetch()}
            />
          ) : (checkpoints.data?.items.length ?? 0) === 0 ? (
            <p className="mt-2 text-[13px] text-muted">
              No checkpoints yet. The worker signs one every 60 s or 1,000 events per stream.
            </p>
          ) : (
            <ul className="mt-3 flex flex-col gap-2">
              {checkpoints.data?.items.map((checkpoint) => (
                <li
                  key={`${checkpoint.stream_id}-${checkpoint.to_seq}`}
                  className="rounded-md border border-hairline bg-paper px-3 py-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-ink">{checkpoint.stream_id}</span>
                    <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
                      seq {checkpoint.to_seq}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    {checkpoint.algorithm} · {formatDateTime(checkpoint.created_at)} ·{" "}
                    {checkpoint.event_count} event(s)
                  </p>
                  <div className="mt-1.5">
                    <HashCopy value={checkpoint.checkpoint_hash} label="checkpoint hash" />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
          <h2 className="text-sm font-semibold text-ink">Trust anchors</h2>
          {keys.isPending ? (
            <div className="mt-3">
              <SkeletonList label="Loading keys…" rows={2} />
            </div>
          ) : keys.isError ? (
            <QueryError
              title="Could not load signing keys"
              error={keys.error}
              onRetry={() => void keys.refetch()}
            />
          ) : (keys.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              icon={<Fingerprint className="size-5" />}
              title="No signing keys"
              description="A checkpoint signing key is created with the first checkpoint."
            />
          ) : (
            <ul className="mt-3 flex flex-col gap-2">
              {keys.data?.items.map((key) => (
                <li key={key.id}>
                  <HashCopy value={key.fingerprint} label="key fingerprint" />
                  <p className="mt-1 text-xs text-muted">
                    {key.algorithm} · {key.status} · created {formatDateTime(key.created_at)}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted">
            Pin these fingerprints when verifying bundles offline:{" "}
            <code className="font-mono">veritas-verify bundle.zip --trust &lt;fingerprint&gt;</code>
          </p>
        </section>
      </div>
    </div>
  );
}
