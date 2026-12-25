export type GoShortcutPath =
  | "/"
  | "/decisions"
  | "/live"
  | "/approvals"
  | "/policies"
  | "/integrity"
  | "/incidents"
  | "/compliance"
  | "/search";

export interface GoShortcut {
  to: GoShortcutPath;
  label: string;
}

/** DESIGN §10.5: g then d/t/a/p/r/i/c (plus overview and search). */
export const GO_SHORTCUTS: Record<string, GoShortcut> = {
  d: { to: "/decisions", label: "Decisions" },
  t: { to: "/live", label: "Live tail" },
  a: { to: "/approvals", label: "Approvals" },
  p: { to: "/policies", label: "Policies" },
  r: { to: "/integrity", label: "Integrity" },
  i: { to: "/incidents", label: "Incidents" },
  c: { to: "/compliance", label: "Compliance" },
  o: { to: "/", label: "Overview" },
  s: { to: "/search", label: "Search" },
};

export interface ShortcutItem {
  keys: string[];
  label: string;
}

export interface ShortcutSection {
  title: string;
  items: ShortcutItem[];
}

export const SHORTCUT_SECTIONS: ShortcutSection[] = [
  {
    title: "General",
    items: [
      { keys: ["Ctrl/⌘ K"], label: "Open the command palette" },
      { keys: ["?"], label: "Show this shortcut map" },
      { keys: ["/"], label: "Focus search" },
      { keys: ["Esc"], label: "Close a dialog or palette" },
    ],
  },
  {
    title: "Go to",
    items: Object.entries(GO_SHORTCUTS).map(([key, target]) => ({
      keys: ["g", key],
      label: target.label,
    })),
  },
  {
    title: "Decision rows",
    items: [
      { keys: ["j"], label: "Next decision" },
      { keys: ["k"], label: "Previous decision" },
      { keys: ["Enter"], label: "Open the highlighted decision" },
    ],
  },
];

/** True when a keyboard event originates from a text-entry control. */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  if (target.isContentEditable) {
    return true;
  }
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    return true;
  }
  return target.closest('[contenteditable="true"], [role="textbox"], [role="combobox"]') !== null;
}

/** True while a modal dialog (palette, shortcut map, drawer) owns focus. */
export function hasOpenDialog(doc: Document = document): boolean {
  return doc.querySelector('[role="dialog"][aria-modal="true"]') !== null;
}
