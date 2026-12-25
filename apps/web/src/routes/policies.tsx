import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ChevronRight, Plus, ShieldCheck } from "lucide-react";
import { useState } from "react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import { formatRelative } from "../lib/format";
import { createPolicy, fetchPolicies, type PolicySummary } from "../lib/policies";

const EXAMPLE_POLICY = `id: high_value_refund_requires_approval
name: High-value refunds need approval
when: 'decision.type == "refund" && decision.amount_usd > 500'
then:
  action: require_approval
  approvers: {role: "finance_approver", min: 1, not_same_as: "requester"}
  sla_minutes: 60
  on_timeout: deny
fail_mode: closed
`;

function PolicyRow({ policy }: { policy: PolicySummary }) {
  return (
    <Link
      to="/policies/$policyId"
      params={{ policyId: policy.id }}
      className="vl-transition flex items-center justify-between gap-3 rounded-md border border-hairline bg-surface px-4 py-3 hover:border-hairline-strong hover:bg-raised"
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-sm font-medium text-ink">{policy.name}</span>
          {policy.active_version !== null ? (
            <Badge tone="verified">active v{policy.active_version}</Badge>
          ) : (
            <Badge tone="neutral">no active version</Badge>
          )}
          <Badge tone="info">current v{policy.current_version}</Badge>
        </div>
        <p className="mt-1 truncate font-mono text-xs text-muted">{policy.id}</p>
      </div>
      <div className="flex shrink-0 items-center gap-2 text-xs text-muted">
        <span title={policy.created_at}>{formatRelative(policy.created_at)}</span>
        <ChevronRight className="size-4" aria-hidden="true" />
      </div>
    </Link>
  );
}

export function PoliciesPage() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [composerOpen, setComposerOpen] = useState(false);
  const [yamlText, setYamlText] = useState(EXAMPLE_POLICY);

  const policies = useInfiniteQuery({
    queryKey: ["policies"],
    queryFn: ({ pageParam, signal }) => fetchPolicies(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
  const items = policies.data?.pages.flatMap((page) => page.items) ?? [];

  const create = useMutation({
    mutationFn: (yaml: string) => createPolicy({ yaml }),
    onSuccess: async (policy) => {
      await queryClient.invalidateQueries({ queryKey: ["policies"] });
      await navigate({ to: "/policies/$policyId", params: { policyId: policy.id } });
    },
  });

  const createError =
    create.error instanceof ApiError || create.error instanceof Error
      ? create.error.message
      : create.error
        ? "Unexpected error."
        : null;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Governance"
        title="Policies"
        description="Versioned policy-as-code with two-person activation. Drafts can be simulated against history before they go live."
        actions={
          <Button
            variant={composerOpen ? "secondary" : "primary"}
            onClick={() => setComposerOpen((open) => !open)}
            aria-expanded={composerOpen}
            aria-controls="policy-composer"
          >
            <Plus className="size-4" aria-hidden="true" />
            {composerOpen ? "Close composer" : "New policy"}
          </Button>
        }
      />

      {composerOpen ? (
        <section
          id="policy-composer"
          aria-label="Create a policy"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <label htmlFor="new-policy-yaml" className="text-[13px] font-medium text-ink">
            Policy document (YAML or JSON)
          </label>
          <p className="mb-2 text-xs text-muted">
            The spec <code>id</code> becomes the immutable policy identifier.
          </p>
          <textarea
            id="new-policy-yaml"
            value={yamlText}
            onChange={(event) => setYamlText(event.target.value)}
            rows={12}
            spellCheck={false}
            className="w-full rounded-md border border-hairline bg-raised px-3 py-2 font-mono text-[13px] text-ink"
          />
          {createError !== null ? (
            <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
              {createError}
            </p>
          ) : null}
          <div className="mt-3 flex items-center gap-2">
            <Button
              onClick={() => create.mutate(yamlText)}
              disabled={create.isPending || yamlText.trim() === ""}
            >
              {create.isPending ? "Creating…" : "Create policy"}
            </Button>
            <span className="text-xs text-muted">
              Created as version 1 (draft); nothing is enforced until activation.
            </span>
          </div>
        </section>
      ) : null}

      {policies.isError ? (
        <ErrorState
          title="Could not load policies"
          error={policies.error}
          onRetry={() => void policies.refetch()}
        />
      ) : null}

      {policies.isPending ? (
        <SkeletonList label="Loading policies…" rows={4} />
      ) : policies.isError ? null : items.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="size-5" />}
          title="No policies yet"
          description="Create a policy from YAML or JSON. It starts as a draft and only applies after activation."
          action={
            <Button variant="secondary" onClick={() => setComposerOpen(true)}>
              <Plus className="size-4" aria-hidden="true" /> New policy
            </Button>
          }
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((policy) => (
            <li key={policy.id}>
              <PolicyRow policy={policy} />
            </li>
          ))}
        </ul>
      )}

      {policies.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void policies.fetchNextPage()}
            disabled={policies.isFetchingNextPage}
          >
            {policies.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
