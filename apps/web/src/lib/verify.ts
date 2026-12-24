/**
 * Browser-side ledger verification helpers.
 *
 * Event hashes follow vl:event:v1:
 *   SHA-256("vl:event:v1\n" || prev_hash_bytes || JCS(event_without_event_hash))
 * Inclusion proofs follow RFC 9162 over event hashes, with
 *   leaf_hash(h) = SHA-256(0x00 || h)
 *   node_hash(l, r) = SHA-256(0x01 || l || r)
 */

import type { LedgerEventDetail } from "./ledger";

const encoder = new TextEncoder();
const GENESIS_HASH = `sha256:${"0".repeat(64)}`;

export function bytesToHex(bytes: Uint8Array): string {
  let out = "";
  for (const byte of bytes) {
    out += byte.toString(16).padStart(2, "0");
  }
  return out;
}

export function parseHash(value: string): Uint8Array {
  const hex = value.startsWith("sha256:") ? value.slice(7) : value;
  if (!/^[0-9a-f]{64}$/.test(hex)) {
    throw new Error("hash must be 64 lowercase hex characters");
  }
  const bytes = new Uint8Array(32);
  for (let i = 0; i < 32; i += 1) {
    bytes[i] = Number.parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return bytes;
}

function concatBytes(parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const size = parts.reduce((total, part) => total + part.byteLength, 0);
  const output = new Uint8Array(size);
  let offset = 0;
  for (const part of parts) {
    output.set(part, offset);
    offset += part.byteLength;
  }
  return output;
}

async function sha256(...parts: Uint8Array[]): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", concatBytes(parts));
  return new Uint8Array(digest);
}

function utf8(value: string): Uint8Array {
  return encoder.encode(value);
}

/**
 * RFC 8785 JSON Canonicalization Scheme for JSON-compatible values.
 * JavaScript's number and string serialization matches ECMAScript/JSON.
 */
export function canonicalJson(value: unknown): string {
  if (value === null) {
    return "null";
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new Error("non-finite numbers are not valid JSON");
    }
    return JSON.stringify(Object.is(value, -0) ? 0 : value);
  }
  if (typeof value === "string") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    const keys = Object.keys(record).sort();
    return `{${keys
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`)
      .join(",")}}`;
  }
  throw new Error("unsupported JSON value");
}

export function computeEventHash(envelope: Record<string, unknown>): Promise<string> {
  const prevRaw = envelope["prev_hash"];
  if (typeof prevRaw !== "string") {
    throw new Error("event envelope has no prev_hash");
  }
  const prev = parseHash(prevRaw);
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(envelope)) {
    if (key !== "event_hash") {
      body[key] = value;
    }
  }
  return sha256(utf8("vl:event:v1\n"), prev, utf8(canonicalJson(body))).then(
    (digest) => `sha256:${bytesToHex(digest)}`,
  );
}

export interface ChainVerification {
  ok: boolean;
  errors: string[];
  checked: number;
  headHash: string | null;
}

/** Verify seq contiguity, prev_hash links and event hashes for an ordered chain slice. */
export async function verifyEventChain(details: LedgerEventDetail[]): Promise<ChainVerification> {
  const errors: string[] = [];
  if (details.length === 0) {
    return { ok: false, errors: ["no events to verify"], checked: 0, headHash: null };
  }
  let expectedPrev = GENESIS_HASH;
  let expectedSeq = 1;
  let headHash: string | null = null;
  let checked = 0;

  for (const detail of details) {
    const position = detail.seq;
    if (position !== expectedSeq) {
      errors.push(`expected seq ${expectedSeq}, found ${position}`);
    }
    const envelope = detail.envelope;
    if (envelope["event_id"] !== detail.event_id) {
      errors.push(`seq ${position}: envelope event_id does not match the record`);
    }
    if (envelope["seq"] !== detail.seq) {
      errors.push(`seq ${position}: envelope seq does not match the record`);
    }
    if (envelope["event_hash"] !== detail.event_hash) {
      errors.push(`seq ${position}: envelope event_hash does not match the record`);
    }
    if (envelope["prev_hash"] !== detail.prev_hash) {
      errors.push(`seq ${position}: envelope prev_hash does not match the record`);
    }
    if (detail.prev_hash !== expectedPrev) {
      errors.push(`seq ${position}: prev_hash does not link to the previous event`);
    }
    try {
      const computed = await computeEventHash(envelope);
      if (computed !== detail.event_hash) {
        errors.push(`seq ${position}: event hash mismatch`);
      }
      expectedPrev = computed;
      headHash = computed;
    } catch (caught) {
      errors.push(
        `seq ${position}: ${caught instanceof Error ? caught.message : "cannot hash event"}`,
      );
    }
    checked += 1;
    expectedSeq = position + 1;
  }

  return { ok: errors.length === 0, errors, checked, headHash };
}

async function leafHash(eventHash: Uint8Array): Promise<Uint8Array> {
  return sha256(new Uint8Array([0]), eventHash);
}

async function nodeHash(left: Uint8Array, right: Uint8Array): Promise<Uint8Array> {
  return sha256(new Uint8Array([1]), left, right);
}

/** Verify an RFC 9162 inclusion proof for a raw 32-byte event hash. */
export async function verifyInclusionProof(
  eventHash: string,
  index: number,
  treeSize: number,
  auditPath: string[],
  root: string,
): Promise<boolean> {
  try {
    const target = parseHash(eventHash);
    const rootBytes = parseHash(root);
    if (treeSize <= 0 || index < 0 || index >= treeSize) {
      return false;
    }
    let fn = index;
    let sn = treeSize - 1;
    let result = await leafHash(target);
    for (const nodeHex of auditPath) {
      const node = parseHash(nodeHex);
      if (sn === 0) {
        return false;
      }
      if ((fn & 1) === 1 || fn === sn) {
        result = await nodeHash(node, result);
        if ((fn & 1) === 0) {
          while (fn !== 0 && (fn & 1) === 0) {
            fn >>= 1;
            sn >>= 1;
          }
        }
      } else {
        result = await nodeHash(result, node);
      }
      fn >>= 1;
      sn >>= 1;
    }
    return sn === 0 && bytesToHex(result) === bytesToHex(rootBytes);
  } catch {
    return false;
  }
}
