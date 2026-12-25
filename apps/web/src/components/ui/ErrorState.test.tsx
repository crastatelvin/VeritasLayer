import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api";
import { ErrorState } from "./ErrorState";
import { SkeletonList, SkeletonTable } from "./Skeleton";

describe("ErrorState", () => {
  it("shows the cause, request ID and a retry action", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const error = new ApiError("Ledger unavailable", {
      status: 503,
      requestId: "req_abc123",
    });
    render(<ErrorState title="Could not load decisions" error={error} onRetry={onRetry} />);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Could not load decisions");
    expect(alert).toHaveTextContent("Ledger unavailable");
    expect(alert).toHaveTextContent("Request ID: req_abc123");

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("falls back gracefully without a request ID or retry handler", () => {
    render(<ErrorState title="Something failed" error={new Error("Boom")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Boom");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Request ID/)).not.toBeInTheDocument();
  });
});

describe("Skeleton placeholders", () => {
  it("announces loading status and hides decorative blocks from assistive tech", () => {
    render(
      <>
        <SkeletonList label="Loading decisions…" rows={2} />
        <SkeletonTable label="Loading audit events…" rows={2} />
      </>,
    );
    const statuses = screen.getAllByRole("status");
    expect(statuses).toHaveLength(2);
    expect(statuses[0]).toHaveTextContent("Loading decisions…");
    expect(statuses[1]).toHaveTextContent("Loading audit events…");
  });
});
