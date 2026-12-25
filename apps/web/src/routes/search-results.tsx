import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { Bot, GitBranch, Search, ScrollText } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList } from "../components/ui/Skeleton";
import { formatDateTime } from "../lib/format";
import { fetchSearch, type SearchKind, type SearchResult } from "../lib/search";

const KIND_ICON: Record<string, typeof Search> = {
  decision: ScrollText,
  trace: GitBranch,
  agent: Bot,
};

/** ts_headline wraps matches in <b>…</b>; render them as <mark>, never as HTML. */
function Highlighted({ text }: { text: string }) {
  const parts = text.split(/(<b>.*?<\/b>)/g);
  return (
    <>
      {parts.map((part, index) =>
        part.startsWith("<b>") && part.endsWith("</b>") ? (
          <mark key={index} className="rounded-sm bg-warning-bg text-ink">
            {part.slice(3, -4)}
          </mark>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </>
  );
}

function ResultTitle({ item }: { item: SearchResult }) {
  if (item.kind === "decision") {
    return (
      <Link
        to="/decisions/$decisionId"
        params={{ decisionId: item.id }}
        search={{ tab: "overview" }}
        className="text-sm font-medium text-ink underline-offset-2 hover:underline"
      >
        {item.title}
      </Link>
    );
  }
  return <span className="text-sm font-medium text-ink">{item.title}</span>;
}

export function SearchPage() {
  const search = useSearch({ from: "/search" });
  const navigate = useNavigate();
  const query = (search.q ?? "").trim();
  const [draft, setDraft] = useState(query);
  const [kind, setKind] = useState<SearchKind | "">("");

  useEffect(() => {
    setDraft(search.q ?? "");
  }, [search.q]);

  useEffect(() => {
    const shouldFocus = search.focus === true || search.focus === "true";
    if (shouldFocus) {
      const input = document.getElementById("ledger-search-input");
      if (input instanceof HTMLInputElement) {
        input.focus();
      }
    }
  }, [search.focus]);

  const results = useInfiniteQuery({
    queryKey: ["search", query, kind],
    queryFn: ({ pageParam, signal }) =>
      fetchSearch(
        { q: query, kind: kind === "" ? undefined : kind },
        pageParam,
        signal,
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    enabled: query !== "",
  });
  const items = results.data?.pages.flatMap((page) => page.items) ?? [];

  function submit() {
    const trimmed = draft.trim();
    if (trimmed === "") {
      return;
    }
    if (trimmed === query) {
      void results.refetch();
      return;
    }
    void navigate({ to: "/search", search: { q: trimmed }, replace: true });
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Evidence"
        title="Search"
        description="Full-text search over redacted decision summaries, decision types, trace names and agent names. Encrypted payloads are never searchable; this is lexical Postgres FTS, not semantic search."
      />

      <form
        role="search"
        className="flex flex-wrap items-end gap-3 rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="min-w-64 flex-1">
          <Input
            id="ledger-search-input"
            label="Search the ledger"
            type="search"
            value={draft}
            maxLength={500}
            placeholder="claim denial, support-agent, …"
            onChange={(event) => setDraft(event.target.value)}
          />
        </div>
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Kind
          <select
            className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
            value={kind}
            onChange={(event) => setKind(event.target.value as SearchKind | "")}
          >
            <option value="">All</option>
            <option value="decision">Decisions</option>
            <option value="trace">Traces</option>
            <option value="agent">Agents</option>
          </select>
        </label>
        <Button type="submit" disabled={draft.trim() === ""}>
          <Search className="size-4" aria-hidden="true" />
          Search
        </Button>
      </form>

      {query === "" ? (
        <EmptyState
          icon={<Search className="size-5" />}
          title="Search the ledger"
          description="Enter a term to search the redacted projections. Results link to the matching decision."
        />
      ) : results.isError ? (
        <ErrorState
          title="Search failed"
          error={results.error}
          onRetry={() => void results.refetch()}
        />
      ) : results.isPending ? (
        <SkeletonList label="Searching the ledger…" rows={3} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Search className="size-5" />}
          title={`No matches for “${query}”`}
          description="Only redacted, non-payload text is indexed. Try a different term or clear the kind filter."
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((item) => {
            const Icon = KIND_ICON[item.kind] ?? Search;
            return (
              <li
                key={`${item.kind}:${item.id}`}
                className="rounded-md border border-hairline bg-surface px-4 py-3 shadow-elev-1"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Icon className="size-4 text-muted" aria-hidden="true" />
                  <Badge tone="neutral">{item.kind}</Badge>
                  <ResultTitle item={item} />
                  <span className="ml-auto text-xs text-muted" title={item.occurred_at}>
                    {formatDateTime(item.occurred_at)}
                  </span>
                </div>
                {item.subtitle !== null && item.subtitle !== "" ? (
                  <p className="mt-1 text-xs text-muted">{item.subtitle}</p>
                ) : null}
                {item.snippet !== null ? (
                  <p className="mt-1.5 text-[13px] text-muted">
                    <Highlighted text={item.snippet} />
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      {results.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void results.fetchNextPage()}
            disabled={results.isFetchingNextPage}
          >
            {results.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
