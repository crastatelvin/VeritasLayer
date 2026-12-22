import { useEffect, useState } from "react";

import { formatDateTime } from "../lib/format";

/** Live SLA countdown. The remaining time is text, never colour alone. */
export function SlaCountdown({ dueAt }: { dueAt: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const remaining = new Date(dueAt).getTime() - now;
  const overdue = remaining < 0;
  const absolute = Math.abs(remaining);
  const minutes = Math.floor(absolute / 60_000);
  const seconds = Math.floor((absolute % 60_000) / 1000);
  return (
    <span className={overdue ? "text-blocked" : "text-muted"}>
      {overdue ? "Overdue by " : "Due in "}
      {minutes}m {seconds}s
      <span className="sr-only"> (due {formatDateTime(dueAt)})</span>
    </span>
  );
}
