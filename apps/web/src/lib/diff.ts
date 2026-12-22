/** Minimal line diff (LCS) for policy spec versions. */

export type DiffKind = "added" | "removed" | "unchanged";

export interface DiffLine {
  kind: DiffKind;
  text: string;
  oldLine?: number;
  newLine?: number;
}

const MAX_CELLS = 250_000;

/**
 * Line-based diff between two texts. Large inputs fall back to a plain
 * removed-then-added block so the UI stays bounded.
 */
export function diffLines(before: string, after: string): DiffLine[] {
  const a = before.split("\n");
  const b = after.split("\n");
  const n = a.length;
  const m = b.length;
  const lines: DiffLine[] = [];

  if (n * m > MAX_CELLS) {
    a.forEach((text, index) => lines.push({ kind: "removed", text, oldLine: index + 1 }));
    b.forEach((text, index) => lines.push({ kind: "added", text, newLine: index + 1 }));
    return lines;
  }

  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      lcs[i]![j] = a[i] === b[j] ? lcs[i + 1]![j + 1]! + 1 : Math.max(lcs[i + 1]![j]!, lcs[i]![j + 1]!);
    }
  }

  let i = 0;
  let j = 0;
  let oldLine = 1;
  let newLine = 1;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      lines.push({ kind: "unchanged", text: a[i]!, oldLine, newLine });
      i += 1;
      j += 1;
      oldLine += 1;
      newLine += 1;
    } else if (lcs[i + 1]![j]! >= lcs[i]![j + 1]!) {
      lines.push({ kind: "removed", text: a[i]!, oldLine });
      i += 1;
      oldLine += 1;
    } else {
      lines.push({ kind: "added", text: b[j]!, newLine });
      j += 1;
      newLine += 1;
    }
  }
  while (i < n) {
    lines.push({ kind: "removed", text: a[i]!, oldLine });
    i += 1;
    oldLine += 1;
  }
  while (j < m) {
    lines.push({ kind: "added", text: b[j]!, newLine });
    j += 1;
    newLine += 1;
  }
  return lines;
}
