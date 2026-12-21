import { Link } from "@tanstack/react-router";

import { BrandMark } from "../components/BrandMark";
import { buttonClassName } from "../components/ui/Button";

export function NotFoundPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-paper px-4 text-center">
      <BrandMark className="size-9" />
      <p className="mt-4 font-mono text-sm text-muted">404</p>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">Page not found</h1>
      <p className="mt-2 max-w-sm text-sm text-muted">
        The page you requested does not exist in this console.
      </p>
      <Link to="/" className={buttonClassName({ className: "mt-6" })}>
        Back to overview
      </Link>
    </div>
  );
}
