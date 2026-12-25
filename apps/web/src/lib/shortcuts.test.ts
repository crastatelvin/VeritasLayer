import { describe, expect, it, vi } from "vitest";

import {
  GO_SHORTCUTS,
  SHORTCUT_SECTIONS,
  hasOpenDialog,
  isEditableTarget,
} from "./shortcuts";

describe("keyboard shortcut registry", () => {
  it("covers the DESIGN §10.5 go-to sequence", () => {
    for (const key of ["d", "t", "a", "p", "r", "i", "c"]) {
      expect(GO_SHORTCUTS[key]).toBeDefined();
    }
    expect(GO_SHORTCUTS["d"]?.to).toBe("/decisions");
    expect(GO_SHORTCUTS["c"]?.to).toBe("/compliance");
  });

  it("lists general, navigation and decision-row shortcuts in the map", () => {
    const titles = SHORTCUT_SECTIONS.map((section) => section.title);
    expect(titles).toEqual(["General", "Go to", "Decision rows"]);
    const rowSection = SHORTCUT_SECTIONS[2];
    expect(rowSection?.items.map((item) => item.label)).toEqual([
      "Next decision",
      "Previous decision",
      "Open the highlighted decision",
    ]);
  });
});

describe("keyboard event guards", () => {
  it("treats inputs, selects, textareas and contenteditable nodes as editable", () => {
    const input = document.createElement("input");
    const select = document.createElement("select");
    const textarea = document.createElement("textarea");
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const inner = document.createElement("span");
    editable.append(inner);
    const button = document.createElement("button");

    expect(isEditableTarget(input)).toBe(true);
    expect(isEditableTarget(select)).toBe(true);
    expect(isEditableTarget(textarea)).toBe(true);
    expect(isEditableTarget(inner)).toBe(true);
    expect(isEditableTarget(button)).toBe(false);
    expect(isEditableTarget(null)).toBe(false);
  });

  it("detects an open modal dialog", () => {
    expect(hasOpenDialog()).toBe(false);
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    document.body.append(dialog);
    expect(hasOpenDialog()).toBe(true);
    dialog.remove();
    expect(hasOpenDialog()).toBe(false);
  });

  it("exposes a stable document query helper", () => {
    const spy = vi.spyOn(document, "querySelector");
    hasOpenDialog();
    expect(spy).toHaveBeenCalledWith('[role="dialog"][aria-modal="true"]');
  });
});
