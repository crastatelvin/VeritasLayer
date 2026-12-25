import { useId } from "react";

import { SHORTCUT_SECTIONS } from "../lib/shortcuts";
import { Dialog } from "./ui/Dialog";
import { Kbd } from "./ui/Kbd";

export function ShortcutMapDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const idBase = useId();
  const titleId = `${idBase}-title`;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      labelledBy={titleId}
      closeLabel="Close keyboard shortcuts"
      className="max-w-lg"
    >
      <div className="border-b border-hairline px-4 py-3 pr-12">
        <h2 id={titleId} className="text-base font-semibold text-ink">
          Keyboard shortcuts
        </h2>
      </div>
      <div role="region" aria-label="Shortcut list" tabIndex={0} className="vl-scrollbar max-h-[70vh] overflow-y-auto px-4 py-3">
        {SHORTCUT_SECTIONS.map((section, sectionIndex) => {
          const headingId = `${idBase}-section-${sectionIndex}`;
          return (
            <section key={section.title} aria-labelledby={headingId} className="mb-4 last:mb-0">
              <h3
                id={headingId}
                className="text-xs font-medium tracking-wide text-muted uppercase"
              >
                {section.title}
              </h3>
              <dl className="mt-2 flex flex-col divide-y divide-hairline">
                {section.items.map((item) => (
                  <div
                    key={item.label}
                    className="flex items-center justify-between gap-4 py-1.5"
                  >
                    <dt className="text-[13px] text-ink">{item.label}</dt>
                    <dd className="flex shrink-0 items-center gap-1">
                      {item.keys.map((key, index) => (
                        <span key={`${item.label}-${key}-${index}`} className="flex items-center gap-1">
                          {index > 0 ? <span className="text-xs text-muted">then</span> : null}
                          <Kbd>{key}</Kbd>
                        </span>
                      ))}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          );
        })}
      </div>
      <p className="border-t border-hairline px-4 py-2.5 text-xs text-muted">
        Shortcuts are ignored while typing in a field or when a dialog is open.
      </p>
    </Dialog>
  );
}
