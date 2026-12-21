import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { AlertTriangle, CheckCircle2, Fingerprint } from "lucide-react";

import { ApiError } from "../lib/api";
import { fetchVersion } from "../lib/version";
import { Badge } from "../components/ui/Badge";
import { Button, buttonClassName } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";

function describeError(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) {
    return error.message;
  }
  return "Unexpected error while contacting the API.";
}

export function OverviewPage() {
  const versionQuery = useQuery({
    queryKey: ["api", "version"],
    queryFn: ({ signal }) => fetchVersion(signal),
    retry: false,
    staleTime: 30_000,
  });
  const requestId =
    versionQuery.error instanceof ApiError ? versionQuery.error.requestId : undefined;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Workspace"
        title="Overview"
        description="Verifiable evidence for AI decisions. This console is the read and governance surface for the ledger; ingest, auth and projections land in M1."
      />

      <section
        aria-label="Ledger status"
        className="flex flex-col gap-2 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium text-ink">Ledger not connected</p>
            <p className="text-[13px] text-muted">
              No events are being recorded yet. Ingest arrives in M1.6 and checkpointing in M1.7 —
              this console never displays placeholder metrics.
            </p>
          </div>
        </div>
        <Badge tone="warning" icon={<AlertTriangle className="size-3.5" />}>
          Not connected
        </Badge>
      </section>

      <div className="grid gap-4 md:grid-cols-2">
        <section
          aria-labelledby="api-status-heading"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <div className="flex items-center justify-between gap-2">
            <h2 id="api-status-heading" className="text-sm font-semibold text-ink">
              API status
            </h2>
            {versionQuery.isPending ? <Badge tone="neutral">Checking…</Badge> : null}
            {versionQuery.isError ? (
              <Badge tone="warning" icon={<AlertTriangle className="size-3.5" />}>
                Unreachable
              </Badge>
            ) : null}
            {versionQuery.isSuccess ? (
              <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
                Connected
              </Badge>
            ) : null}
          </div>

          <div className="mt-3 text-sm">
            {versionQuery.isPending ? (
              <p role="status" className="text-muted">
                Querying <code className="font-mono text-[13px]">/v1/version</code>…
              </p>
            ) : null}

            {versionQuery.isError ? (
              <div className="flex flex-col gap-2">
                <p className="text-ink">{describeError(versionQuery.error)}</p>
                {requestId !== undefined ? (
                  <p className="font-mono text-xs text-muted">request_id: {requestId}</p>
                ) : null}
                <p className="text-[13px] text-muted">
                  Start the API with{" "}
                  <code className="rounded-sm bg-raised px-1.5 py-0.5 font-mono text-xs">
                    make dev-api
                  </code>{" "}
                  and retry.
                </p>
                <div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void versionQuery.refetch()}
                  >
                    Retry
                  </Button>
                </div>
              </div>
            ) : null}

            {versionQuery.isSuccess ? (
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
                <dt className="text-muted">Service</dt>
                <dd className="font-mono text-ink">{versionQuery.data.service}</dd>
                <dt className="text-muted">Version</dt>
                <dd className="font-mono text-ink">{versionQuery.data.version}</dd>
                <dt className="text-muted">Environment</dt>
                <dd className="font-mono text-ink">{versionQuery.data.environment}</dd>
                <dt className="text-muted">Event spec</dt>
                <dd className="font-mono text-ink">{versionQuery.data.event_spec_version}</dd>
              </dl>
            ) : null}
          </div>
        </section>

        <section
          aria-labelledby="next-heading"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <h2 id="next-heading" className="text-sm font-semibold text-ink">
            Next milestones
          </h2>
          <ol className="mt-3 flex flex-col gap-2 text-[13px] text-muted">
            <li>
              <span className="font-medium text-ink">M1.6–M1.13</span> — ingest, checkpoints,
              decisions feed and proof download.
            </li>
            <li>
              <span className="font-medium text-ink">M2</span> — evidence packs, template explainer
              and provider-agnostic LLM adapters.
            </li>
            <li>
              <span className="font-medium text-ink">M3</span> — policies, approvals, incidents,
              compliance and audit packets.
            </li>
          </ol>
        </section>
      </div>

      <EmptyState
        icon={<Fingerprint className="size-5" />}
        title="No decisions yet"
        description="This workspace has no recorded decisions. Once ingest lands in M1.6, every decision will appear here with its hash chain, checkpoint proof and verification status."
        action={
          <Link
            to="/design/tokens"
            className={buttonClassName({ variant: "secondary", size: "sm" })}
          >
            View design tokens
          </Link>
        }
      />
    </div>
  );
}
