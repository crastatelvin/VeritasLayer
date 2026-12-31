import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { AlertTriangle, CheckCircle2, ScrollText } from "lucide-react";

import { Badge } from "../components/ui/Badge";
import { Button, buttonClassName } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { PageHeader } from "../components/ui/PageHeader";
import { Skeleton } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import { cn } from "../lib/cn";
import { fetchDecisions } from "../lib/decisions";
import { fetchLedgerStreams } from "../lib/ledger";
import { formatRelative } from "../lib/format";
import { fetchOnboarding, ONBOARDING_QUERY_KEY } from "../lib/onboarding";
import { fetchVersion } from "../lib/version";

export function OverviewPage() {
  const versionQuery = useQuery({
    queryKey: ["api", "version"],
    queryFn: ({ signal }) => fetchVersion(signal),
    retry: false,
    staleTime: 30_000,
  });
  const streamsQuery = useQuery({
    queryKey: ["ledger", "streams"],
    queryFn: ({ signal }) => fetchLedgerStreams(signal),
  });
  const decisionsQuery = useQuery({
    queryKey: ["decisions", "recent"],
    queryFn: ({ signal }) => fetchDecisions({}, null, signal),
  });
  const onboardingQuery = useQuery({
    queryKey: ONBOARDING_QUERY_KEY,
    queryFn: ({ signal }) => fetchOnboarding(signal),
    retry: false,
    staleTime: 30_000,
  });

  const requestId =
    versionQuery.error instanceof ApiError ? versionQuery.error.requestId : undefined;
  const streams = streamsQuery.data?.items ?? [];
  const totalEvents = streams.reduce((total, stream) => total + stream.event_count, 0);
  const pendingEvents = streams.reduce(
    (total, stream) => total + (stream.head_seq - stream.checkpointed_seq),
    0,
  );
  const recent = decisionsQuery.data?.items.slice(0, 5) ?? [];

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Workspace"
        title="Overview"
        description="Verifiable evidence for AI decisions. This console is the read and governance surface for the ledger."
      />

      <section
        aria-label="Setup status"
        className={cn(
          "flex min-h-[8rem] flex-col gap-2 rounded-lg border px-4 py-3 sm:min-h-[4.75rem] sm:flex-row sm:items-center sm:justify-between",
          onboardingQuery.isSuccess && !onboardingQuery.data.completed
            ? "border-verdict/30 bg-verdict-bg"
            : "border-hairline bg-surface",
        )}
      >
        {onboardingQuery.isPending ? (
          <>
            <div role="status" aria-live="polite" className="flex min-w-0 flex-col gap-2">
              <span className="sr-only">Loading setup status…</span>
              <Skeleton className="h-5 w-48 max-w-full" />
              <Skeleton className="h-4 w-full max-w-sm" />
            </div>
            <Skeleton className="h-8 w-28 shrink-0" />
          </>
        ) : onboardingQuery.isError ? (
          <>
            <div>
              <p className="text-sm font-medium text-ink">Setup status unavailable</p>
              <p className="text-[13px] text-muted">
                We could not check onboarding progress right now.
              </p>
            </div>
            <Badge tone="neutral">Unknown</Badge>
          </>
        ) : onboardingQuery.data.completed ? (
          <>
            <div>
              <p className="text-sm font-medium text-ink">Workspace onboarding complete</p>
              <p className="text-[13px] text-muted">
                Your first verifiable decision is recorded and the ledger is ready for
                production traffic.
              </p>
            </div>
            <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
              Ready
            </Badge>
          </>
        ) : (
          <>
            <div>
              <p className="text-sm font-medium text-ink">Finish workspace onboarding</p>
              <p className="text-[13px] text-muted">
                Connect an agent, record the first verifiable decision and invite your team.
              </p>
            </div>
            <Link
              to="/onboarding"
              className={buttonClassName({ size: "sm", className: "shrink-0" })}
            >
              Continue onboarding
            </Link>
          </>
        )}
      </section>

      <section
        aria-label="Ledger status"
        className="flex flex-col gap-2 rounded-lg border border-hairline bg-surface px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex items-start gap-2.5">
          {streamsQuery.isError ? (
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-verified" aria-hidden="true" />
          )}
          <div>
            <p className="text-sm font-medium text-ink">
              {streamsQuery.isPending
                ? "Checking ledger…"
                : streamsQuery.isError
                  ? "Ledger unreachable"
                  : streams.length === 0
                    ? "Ledger connected · no events yet"
                    : `Ledger connected · ${totalEvents} event(s) across ${streams.length} stream(s)`}
            </p>
            <p className="text-[13px] text-muted">
              {streamsQuery.isError
                ? "The API is up but the ledger could not be read."
                : pendingEvents > 0
                  ? `${pendingEvents} event(s) not yet covered by a signed checkpoint.`
                  : "All recorded events are covered by signed checkpoints."}
            </p>
          </div>
        </div>
        {streamsQuery.isPending ? (
          <Badge tone="neutral">Checking…</Badge>
        ) : streamsQuery.isError ? (
          <Badge tone="warning" icon={<AlertTriangle className="size-3.5" />}>
            Unreachable
          </Badge>
        ) : (
          <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
            Connected
          </Badge>
        )}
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
                <p className="text-ink">
                  {versionQuery.error instanceof Error
                    ? versionQuery.error.message
                    : "Unexpected error while contacting the API."}
                </p>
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
                  <Button variant="secondary" size="sm" onClick={() => void versionQuery.refetch()}>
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
            Release readiness
          </h2>
          <ol className="mt-3 flex flex-col gap-2 text-[13px] text-muted">
            <li>
              <span className="font-medium text-verified">API v1 frozen</span> — OpenAPI contract,
              SDKs and verifier packages are versioned for the release candidate.
            </li>
            <li>
              <span className="font-medium text-ink">Launch gate</span> — internal security and
              SOC 2 readiness evidence is complete; external pentest, auditor and counsel review
              remain open.
            </li>
            <li>
              <span className="font-medium text-ink">GA</span> — production deployment, 30-day SLO
              history, on-call and design-partner conversion remain before the v2.0.0 tag.
            </li>
          </ol>
        </section>
      </div>

      <section aria-labelledby="recent-heading" className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
        <div className="flex items-center justify-between gap-2">
          <h2 id="recent-heading" className="text-sm font-semibold text-ink">
            Recent decisions
          </h2>
          <Link to="/decisions" className="text-[13px] text-verdict hover:underline">
            View all
          </Link>
        </div>
        {decisionsQuery.isPending ? (
          <div role="status" aria-live="polite" className="mt-3 flex flex-col gap-2">
            <span className="sr-only">Loading decisions…</span>
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : decisionsQuery.isError ? (
          <ErrorState
            className="mt-3"
            compact
            title="Could not load decisions"
            error={decisionsQuery.error}
            onRetry={() => void decisionsQuery.refetch()}
          />
        ) : recent.length === 0 ? (
          <p className="mt-2 text-[13px] text-muted">
            No decisions recorded yet. Ingest a trace or decision via{" "}
            <code className="font-mono">POST /v1/ingest</code>.
          </p>
        ) : (
          <ul className="mt-2 flex flex-col divide-y divide-hairline">
            {recent.map((decision) => (
              <li key={decision.decision_id}>
                <Link
                  to="/decisions/$decisionId"
                  params={{ decisionId: decision.decision_id }}
                  search={{ tab: "overview" }}
                  className="vl-transition flex items-center justify-between gap-3 rounded-sm px-1 py-2 hover:bg-raised"
                >
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium text-ink">
                      {decision.decision_type}
                    </span>
                    <span className="block truncate text-xs text-muted">
                      {decision.summary ?? decision.decision_id}
                    </span>
                  </span>
                  <span className="shrink-0 text-xs text-muted">
                    {formatRelative(decision.occurred_at)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {recent.length === 0 && !decisionsQuery.isPending && !decisionsQuery.isError ? (
        <EmptyState
          icon={<ScrollText className="size-5" />}
          title="No decisions yet"
          description="Once an agent ingests a decision it appears here with its hash chain, checkpoint proof and verification status."
          action={
            <Link to="/integrity" className={buttonClassName({ variant: "secondary", size: "sm" })}>
              View ledger integrity
            </Link>
          }
        />
      ) : null}
    </div>
  );
}
