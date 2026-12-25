import { Rows2, Rows3 } from "lucide-react";

import { useDensity } from "../lib/density";

export function DensityToggle() {
  const { density, toggleDensity } = useDensity();
  const label =
    density === "compact" ? "Switch to comfortable density" : "Switch to compact density";
  return (
    <button
      type="button"
      onClick={toggleDensity}
      aria-label={label}
      title={label}
      className="vl-transition inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-raised hover:text-ink"
    >
      {density === "compact" ? (
        <Rows3 className="size-4" aria-hidden="true" />
      ) : (
        <Rows2 className="size-4" aria-hidden="true" />
      )}
    </button>
  );
}
