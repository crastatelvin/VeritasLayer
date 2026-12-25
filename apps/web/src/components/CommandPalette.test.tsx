import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { CommandPalette, type PaletteCommand } from "./CommandPalette";

function makeCommands(): { commands: PaletteCommand[]; runs: ReturnType<typeof vi.fn>[] } {
  const runs = [vi.fn(), vi.fn(), vi.fn()];
  const commands: PaletteCommand[] = [
    {
      id: "nav:decisions",
      label: "Decisions",
      group: "Navigate",
      keywords: ["ledger", "rows"],
      hint: "g d",
      run: runs[0] as () => void,
    },
    {
      id: "nav:compliance",
      label: "Compliance",
      group: "Navigate",
      keywords: ["frameworks", "audit"],
      run: runs[1] as () => void,
    },
    {
      id: "action:billing",
      label: "Open billing settings",
      group: "Actions",
      keywords: ["invoice", "plan"],
      run: runs[2] as () => void,
    },
  ];
  return { commands, runs };
}

describe("CommandPalette", () => {
  it("focuses its input, filters by label and keywords, and reports no matches", async () => {
    const user = userEvent.setup();
    const { commands } = makeCommands();
    render(<CommandPalette open onClose={vi.fn()} commands={commands} />);

    const input = screen.getByRole("combobox", { name: "Search commands" });
    expect(input).toHaveFocus();
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Decisions/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Compliance/ })).toBeInTheDocument();

    await user.type(input, "invoice");
    expect(screen.queryByRole("option", { name: /Decisions/ })).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Open billing settings/ })).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "zzzz");
    expect(screen.getByText("No commands match “zzzz”.")).toBeInTheDocument();
  });

  it("moves the active option with arrow keys and runs it on Enter", async () => {
    const user = userEvent.setup();
    const { commands, runs } = makeCommands();
    const onClose = vi.fn();
    render(<CommandPalette open onClose={onClose} commands={commands} />);

    expect(screen.getByRole("combobox", { name: "Search commands" })).toHaveFocus();
    expect(screen.getByRole("option", { name: /Decisions/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("option", { name: /Compliance/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await user.keyboard("{ArrowUp}");
    await user.keyboard("{Enter}");

    expect(runs[0]).toHaveBeenCalledTimes(1);
    expect(runs[1]).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("offers a ledger search command for a non-empty query", async () => {
    const user = userEvent.setup();
    const { commands } = makeCommands();
    const onSearch = vi.fn();
    const onClose = vi.fn();
    render(
      <CommandPalette open onClose={onClose} commands={commands} onSearch={onSearch} />,
    );

    await user.type(screen.getByRole("combobox", { name: "Search commands" }), "claim denial");
    expect(
      screen.getByRole("option", { name: "Search the ledger for “claim denial”" }),
    ).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{Enter}");
    expect(onSearch).toHaveBeenCalledWith("claim denial");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape", async () => {
    const user = userEvent.setup();
    const { commands } = makeCommands();
    const onClose = vi.fn();
    render(<CommandPalette open onClose={onClose} commands={commands} />);

    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
