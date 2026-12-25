import { Search } from "lucide-react";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { cn } from "../lib/cn";
import { Dialog } from "./ui/Dialog";
import { Kbd } from "./ui/Kbd";

export interface PaletteCommand {
  id: string;
  label: string;
  group: string;
  icon?: ReactNode;
  hint?: string;
  keywords?: string[];
  run: () => void;
}

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  commands: PaletteCommand[];
  /** When provided, a "search the ledger" action is offered for a non-empty query. */
  onSearch?: (query: string) => void;
}

function matches(command: PaletteCommand, tokens: string[]): boolean {
  if (tokens.length === 0) {
    return true;
  }
  const haystack = [command.label, command.group, ...(command.keywords ?? [])]
    .join(" ")
    .toLowerCase();
  return tokens.every((token) => haystack.includes(token));
}

export function CommandPalette({ open, onClose, commands, onSearch }: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const idBase = useId();
  const titleId = `${idBase}-title`;
  const listId = `${idBase}-list`;
  const optionId = (index: number) => `${idBase}-option-${index}`;

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
    }
  }, [open]);

  const trimmed = query.trim();

  const results = useMemo<PaletteCommand[]>(() => {
    const tokens = trimmed.toLowerCase().split(/\s+/).filter(Boolean);
    const filtered = commands.filter((command) => matches(command, tokens));
    if (trimmed !== "" && onSearch !== undefined) {
      const searchCommand: PaletteCommand = {
        id: "__search",
        label: `Search the ledger for “${trimmed}”`,
        group: "Search",
        icon: <Search className="size-4" aria-hidden="true" />,
        keywords: ["search", "ledger", "find", trimmed],
        run: () => onSearch(trimmed),
      };
      return [searchCommand, ...filtered];
    }
    return filtered;
  }, [commands, onSearch, trimmed]);

  useEffect(() => {
    if (activeIndex >= results.length) {
      setActiveIndex(Math.max(0, results.length - 1));
    }
  }, [activeIndex, results.length]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const element = document.getElementById(optionId(activeIndex));
    if (element !== null && typeof element.scrollIntoView === "function") {
      element.scrollIntoView({ block: "nearest" });
    }
    // optionId depends only on the stable idBase prefix.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeIndex, open, results]);

  const groups = useMemo(() => {
    const grouped: Array<{
      name: string;
      items: Array<{ command: PaletteCommand; index: number }>;
    }> = [];
    results.forEach((command, index) => {
      let group = grouped.find((candidate) => candidate.name === command.group);
      if (group === undefined) {
        group = { name: command.group, items: [] };
        grouped.push(group);
      }
      group.items.push({ command, index });
    });
    return grouped;
  }, [results]);

  function select(command: PaletteCommand) {
    onClose();
    command.run();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (results.length > 0) {
        setActiveIndex((index) => (index + 1) % results.length);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (results.length > 0) {
        setActiveIndex((index) => (index - 1 + results.length) % results.length);
      }
    } else if (event.key === "Home") {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActiveIndex(Math.max(0, results.length - 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const command = results[activeIndex];
      if (command !== undefined) {
        select(command);
      }
    }
  }

  const activeOption = results[activeIndex];

  return (
    <Dialog
      open={open}
      onClose={onClose}
      labelledBy={titleId}
      initialFocusRef={inputRef}
      hideClose
      placement="top"
      className="max-w-xl overflow-hidden"
    >
      <h2 id={titleId} className="sr-only">
        Command palette
      </h2>
      <div className="flex items-center gap-2 border-b border-hairline px-4">
        <Search className="size-4 shrink-0 text-muted" aria-hidden="true" />
        <input
          ref={inputRef}
          type="text"
          role="combobox"
          aria-expanded="true"
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeOption !== undefined ? optionId(activeIndex) : undefined}
          aria-label="Search commands"
          autoComplete="off"
          spellCheck={false}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActiveIndex(0);
          }}
          onKeyDown={handleKeyDown}
          placeholder="Jump to a page or run a command…"
          className="h-12 w-full bg-transparent text-sm text-ink placeholder:text-muted focus:outline-none"
        />
      </div>
      <div
        id={listId}
        role="listbox"
        aria-label="Commands"
        className="vl-scrollbar max-h-[min(60vh,420px)] overflow-y-auto p-2"
      >
        {results.length === 0 ? (
          <p role="status" className="px-3 py-6 text-sm text-muted">
            No commands match “{trimmed}”.
          </p>
        ) : (
          groups.map((group) => (
            <div key={group.name} role="group" aria-label={group.name} className="mb-1 last:mb-0">
              <p
                aria-hidden="true"
                className="px-2.5 pt-2 pb-1 text-xs font-medium tracking-wide text-muted uppercase"
              >
                {group.name}
              </p>
              {group.items.map(({ command, index }) => {
                const active = index === activeIndex;
                return (
                  <div
                    key={command.id}
                    id={optionId(index)}
                    role="option"
                    aria-selected={active}
                    onMouseMove={() => setActiveIndex(index)}
                    onClick={() => select(command)}
                    className={cn(
                      "vl-transition flex cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-2 text-sm",
                      active ? "bg-verdict-bg text-verdict" : "text-ink hover:bg-raised",
                    )}
                  >
                    <span className="shrink-0" aria-hidden="true">
                      {command.icon}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{command.label}</span>
                    {command.hint !== undefined ? (
                      <Kbd className={cn("shrink-0", active && "border-verdict/30")}>
                        {command.hint}
                      </Kbd>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-paper px-4 py-2 text-xs text-muted">
        <span className="flex items-center gap-1.5">
          <Kbd>↑</Kbd>
          <Kbd>↓</Kbd>
          <span>navigate</span>
          <Kbd>↵</Kbd>
          <span>open</span>
        </span>
        <span className="flex items-center gap-1.5">
          <Kbd>Esc</Kbd>
          <span>close</span>
        </span>
      </div>
    </Dialog>
  );
}
