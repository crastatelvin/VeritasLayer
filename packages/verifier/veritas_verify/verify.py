"""End-to-end offline verification of bundle format v1 (DESIGN §5.7).

Checks, in order:

1. ``manifest.json`` schema and every listed file's SHA-256.
2. Trust anchors: required key fingerprints must be pinned; without pins the
   result is self-consistency only and is accepted only with ``allow_unpinned``.
3. Every event's hash (and, in full mode, chain continuity and seq contiguity).
4. Every checkpoint: hash, signature, key trust/validity window, chain link and
   Merkle root over the stream prefix (full mode) or inclusion proofs (proof mode).
5. Optional external anchor receipts: bound to checkpoints; cryptographic
   RFC 3161/Rekor verification is a P1 hook and is reported as unverified.
6. Payload files: ciphertext SHA-256 and plaintext JCS hash against the envelope;
   a missing payload needs a later tombstone (``data.erased``/``retention.expired``).

The verifier makes no network calls and trusts nothing but the pinned key
fingerprints supplied by the caller.
"""

from __future__ import annotations

import json
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .bundle import (
    load_keys,
    load_manifest,
    verify_manifest_files,
)
from .canonical import canonicalize, format_hash, normalize_hash, parse_hash, sha256_bytes
from .checkpoints import PublicKey, verify_checkpoint_chain
from .events import GENESIS_HASH, verify_event_chain, verify_event_hash
from .merkle import MerkleTree, verify_inclusion_proof

TOMBSTONE_EVENTS = frozenset({"data.erased", "retention.expired"})
_MAX_BUNDLE_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024


class BundleFormatError(ValueError):
    """A bundle file is malformed or unsafe."""


@dataclass(frozen=True)
class VerifyOptions:
    trust_fingerprints: frozenset[str] = frozenset()
    allow_unpinned: bool = False
    require_anchors: bool = False


@dataclass
class VerificationReport:
    ok: bool = True
    mode: str = ""
    org_id: str = ""
    streams: int = 0
    events: int = 0
    checkpoints: int = 0
    proofs: int = 0
    payloads: int = 0
    tombstones: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.ok = False
        self.errors.append(message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "org_id": self.org_id,
            "streams": self.streams,
            "events": self.events,
            "checkpoints": self.checkpoints,
            "proofs": self.proofs,
            "payloads": self.payloads,
            "tombstones": self.tombstones,
            "anchors": self.anchors,
            "warnings": self.warnings,
            "errors": self.errors,
        }


@contextmanager
def open_bundle(path: Path) -> Iterator[Path]:
    """Yield a bundle directory, safely extracting a zip to a temporary directory."""
    path = Path(path)
    if path.is_dir():
        yield path
        return
    if path.is_file() and zipfile.is_zipfile(path):
        with tempfile.TemporaryDirectory(prefix="vl-verify-") as tmp:
            target = Path(tmp)
            with zipfile.ZipFile(path) as archive:
                total = sum(info.file_size for info in archive.infolist())
                if total > _MAX_BUNDLE_UNCOMPRESSED_BYTES:
                    raise BundleFormatError("bundle zip exceeds the uncompressed size limit")
                for info in archive.infolist():
                    pure = PurePosixPath(info.filename)
                    if pure.is_absolute() or ".." in pure.parts:
                        raise BundleFormatError(f"unsafe path in bundle zip: {info.filename!r}")
                archive.extractall(target)  # members validated above
            yield target
        return
    raise OSError(f"not a bundle directory or zip file: {path}")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise BundleFormatError(f"{path.name}:{number}: invalid JSON ({exc})") from exc
        if not isinstance(value, dict):
            raise BundleFormatError(f"{path.name}:{number}: expected a JSON object")
        items.append(value)
    return items


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BundleFormatError(f"{path.name}: invalid JSON ({exc})") from exc


def verify_bundle(path: Path, options: VerifyOptions | None = None) -> VerificationReport:
    """Verify a bundle directory or zip offline. Never raises for invalid bundles."""
    opts = options or VerifyOptions()
    try:
        with open_bundle(Path(path)) as bundle_dir:
            return _verify_bundle_dir(bundle_dir, opts)
    except BundleFormatError as exc:
        report = VerificationReport()
        report.fail(str(exc))
        return report


def _verify_bundle_dir(bundle_dir: Path, options: VerifyOptions) -> VerificationReport:
    report = VerificationReport()
    try:
        manifest = load_manifest(bundle_dir)
    except (OSError, ValueError) as exc:
        report.fail(f"manifest.json is invalid: {exc}")
        return report
    report.mode = manifest.mode
    report.org_id = manifest.org_id
    report.streams = len(manifest.streams)

    # --- 1. Manifest and file digests -------------------------------------
    report.errors.extend(verify_manifest_files(bundle_dir, manifest))
    required_files = {"keys.json", "checkpoints.jsonl"}
    required_files.add("events.jsonl" if manifest.mode == "full" else "proofs.jsonl")
    for name in sorted(required_files):
        if name not in manifest.files:
            report.fail(f"manifest does not list required file {name}")

    # --- 2. Trust anchors -------------------------------------------------
    trust: set[str] | None = None
    if options.trust_fingerprints:
        from .checkpoints import normalize_fingerprint

        try:
            trust = {normalize_fingerprint(fp) for fp in options.trust_fingerprints}
        except ValueError as exc:
            report.fail(f"invalid trust fingerprint: {exc}")
            trust = None
    if trust is None and not options.allow_unpinned:
        report.warnings.append("no trust anchors supplied: checking self-consistency only")
        report.fail("no trust anchors supplied; pass --trust <fingerprint> or --allow-unpinned")
    if trust is not None:
        for fingerprint in manifest.key_fingerprints_required:
            if fingerprint not in trust:
                report.fail(f"required signing key is not trusted: {fingerprint}")

    # --- 3. Keys, events and checkpoints ----------------------------------
    try:
        keys: dict[str, PublicKey] = load_keys(bundle_dir)
    except (OSError, ValueError) as exc:
        report.fail(f"keys.json is invalid: {exc}")
        return report

    events: list[dict[str, Any]] = []
    if (bundle_dir / "events.jsonl").is_file():
        events = _read_jsonl(bundle_dir / "events.jsonl")
    elif manifest.mode == "full":
        report.fail("events.jsonl is missing in a full bundle")
    report.events = len(events)

    events_by_id: dict[str, dict[str, Any]] = {}
    events_by_stream: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        event_id = event.get("event_id")
        stream_id = event.get("stream_id")
        if not isinstance(event_id, str) or not isinstance(stream_id, str):
            report.fail("event without event_id/stream_id")
            continue
        if event_id in events_by_id:
            report.fail(f"duplicate event_id {event_id}")
        events_by_id[event_id] = event
        events_by_stream.setdefault(stream_id, []).append(event)
        if event.get("org_id") != manifest.org_id:
            report.fail(f"event {event_id} belongs to another org")
        if not verify_event_hash(event):
            report.fail(f"event {event_id}: event_hash mismatch")

    if manifest.mode == "full":
        manifest_streams = {stream.stream_id: stream for stream in manifest.streams}
        for stream_id, stream_events in events_by_stream.items():
            declared = manifest_streams.get(stream_id)
            if declared is None:
                report.fail(f"stream {stream_id!r} is not listed in the manifest")
                continue
            raw_seqs = [event.get("seq") for event in stream_events]
            if not all(isinstance(seq, int) and not isinstance(seq, bool) for seq in raw_seqs):
                report.fail(f"stream {stream_id}: events with non-integer seq")
                continue
            seqs: list[int] = list(raw_seqs)  # type: ignore[arg-type]
            if len(set(seqs)) != len(seqs):
                report.fail(f"stream {stream_id}: duplicate seq in events")
            if seqs != sorted(seqs):
                report.fail(f"stream {stream_id}: events are not in seq order")
            start_seq = seqs[0]
            if start_seq != declared.from_seq or seqs[-1] != declared.to_seq:
                report.fail(
                    f"stream {stream_id}: manifest range {declared.from_seq}..{declared.to_seq} "
                    f"does not match events {seqs[0]}..{seqs[-1]}"
                )
            if len(stream_events) != declared.event_count:
                report.fail(f"stream {stream_id}: event_count does not match manifest")
            try:
                expected_prev = (
                    GENESIS_HASH
                    if seqs[0] == 1
                    else parse_hash(str(stream_events[0].get("prev_hash", "")))
                )
            except ValueError:
                report.fail(f"stream {stream_id}: first event has an invalid prev_hash")
                continue
            if seqs[0] != 1:
                report.warnings.append(
                    f"stream {stream_id}: range starts at seq {seqs[0]}; "
                    "the first chain link is not anchored to genesis"
                )
            report.errors.extend(
                f"stream {stream_id}: {error}"
                for error in verify_event_chain(
                    stream_events,
                    expected_prev_hash=expected_prev,
                    expected_start_seq=start_seq,
                )
            )

    checkpoints: list[dict[str, Any]] = []
    try:
        checkpoints = _read_jsonl(bundle_dir / "checkpoints.jsonl")
    except (OSError, BundleFormatError) as exc:
        report.fail(f"checkpoints.jsonl is invalid: {exc}")
    report.checkpoints = len(checkpoints)
    checkpoints_by_stream: dict[str, list[dict[str, Any]]] = {}
    for checkpoint in checkpoints:
        stream = checkpoint.get("stream_id")
        if not isinstance(stream, str):
            report.fail("checkpoint without stream_id")
            continue
        checkpoints_by_stream.setdefault(stream, []).append(checkpoint)
    for _stream_id, chain in checkpoints_by_stream.items():
        chain.sort(key=lambda c: c.get("to_seq", 0))
        report.errors.extend(
            verify_checkpoint_chain(
                chain, keys, trust_fingerprints=trust, allow_unpinned=options.allow_unpinned
            )
        )

    # Level-4 Merkle commitments: rebuild prefix trees in full mode.
    if manifest.mode == "full":
        for checkpoint in checkpoints:
            stream_events = events_by_stream.get(str(checkpoint.get("stream_id")), [])
            to_seq = checkpoint.get("to_seq")
            if not isinstance(to_seq, int):
                continue
            prefix = [
                parse_hash(str(event["event_hash"]))
                for event in stream_events
                if isinstance(event.get("seq"), int) and event["seq"] <= to_seq
            ]
            if len(prefix) != to_seq:
                report.fail(
                    f"checkpoint {checkpoint.get('stream_id')} to_seq={to_seq}: "
                    f"cannot rebuild prefix ({len(prefix)} events)"
                )
                continue
            if MerkleTree(prefix).root != parse_hash(str(checkpoint.get("merkle_root", ""))):
                report.fail(
                    f"checkpoint {checkpoint.get('stream_id')} to_seq={to_seq}: "
                    "Merkle root does not match event prefix"
                )

    # --- Proofs (proof mode and optional in full mode) -------------------
    proofs: list[dict[str, Any]] = []
    if (bundle_dir / "proofs.jsonl").is_file():
        proofs = _read_jsonl(bundle_dir / "proofs.jsonl")
    elif manifest.mode == "proof":
        report.fail("proofs.jsonl is missing in a proof bundle")
    checkpoints_by_hash = {
        normalize_hash(str(cp.get("checkpoint_hash", ""))): cp
        for cp in checkpoints
        if cp.get("checkpoint_hash")
    }
    for index, proof in enumerate(proofs):
        label = f"proof[{index}]"
        try:
            event_hash = parse_hash(str(proof["event_hash"]))
            checkpoint_hash = normalize_hash(str(proof["checkpoint_hash"]))
            audit_path = [parse_hash(str(node)) for node in proof["audit_path"]]
            leaf_index = int(proof["index"])
            tree_size = int(proof["tree_size"])
        except (KeyError, TypeError, ValueError) as exc:
            report.fail(f"{label}: malformed ({exc})")
            continue
        proof_checkpoint = checkpoints_by_hash.get(checkpoint_hash)
        if proof_checkpoint is None:
            report.fail(f"{label}: references an unknown checkpoint")
            continue
        if tree_size != proof_checkpoint.get("to_seq"):
            report.fail(f"{label}: tree_size does not match the checkpoint to_seq")
            continue
        included_event = events_by_id.get(str(proof.get("event_id")))
        if included_event is None:
            report.fail(f"{label}: event is not included in events.jsonl")
            continue
        if normalize_hash(str(included_event.get("event_hash", ""))) != format_hash(event_hash):
            report.fail(f"{label}: event_hash does not match the included event")
            continue
        if not verify_inclusion_proof(
            event_hash,
            leaf_index,
            tree_size,
            audit_path,
            parse_hash(str(proof_checkpoint["merkle_root"])),
        ):
            report.fail(f"{label}: inclusion proof does not verify against the checkpoint")
            continue
        report.proofs += 1

    # --- 5. Anchors -------------------------------------------------------
    anchors_path = bundle_dir / "anchors.json"
    if anchors_path.is_file():
        try:
            anchors = _load_json(anchors_path)
        except BundleFormatError as exc:
            report.fail(str(exc))
            anchors = []
        if not isinstance(anchors, list):
            report.fail("anchors.json must contain a JSON array")
            anchors = []
        checkpoint_hashes = set(checkpoints_by_hash)
        for index, anchor in enumerate(anchors):
            if not isinstance(anchor, dict):
                report.fail(f"anchor[{index}]: expected an object")
                continue
            kind = anchor.get("kind")
            bound = normalize_hash(str(anchor.get("checkpoint_hash", "")))
            if kind not in ("rfc3161", "rekor"):
                report.fail(f"anchor[{index}]: unknown kind {kind!r}")
            elif bound not in checkpoint_hashes:
                report.fail(f"anchor[{index}]: references an unknown checkpoint")
            else:
                report.anchors.append(f"{kind}:{bound}")
        if anchors:
            report.warnings.append(
                "anchor receipts are bound to checkpoints but were not cryptographically "
                "verified (RFC 3161/Rekor verification is P1)"
            )
    if options.require_anchors:
        if not report.anchors:
            report.fail("no valid external anchor receipts present")
        else:
            report.fail("cryptographic anchor verification is not implemented yet (P1)")

    # --- 6. Payloads and tombstones ---------------------------------------
    payload_files = {
        path: digest for path, digest in manifest.files.items() if path.startswith("payloads/")
    }
    tombstones = [event for event in events if event.get("event_type") in TOMBSTONE_EVENTS]
    if payload_files:
        covered: set[str] = set()
        for relative_path, expected in payload_files.items():
            name = PurePosixPath(relative_path).name
            event_id, _, suffix = name.partition(".")
            payload_event = events_by_id.get(event_id)
            if payload_event is None:
                report.fail(f"payload for unknown event: {relative_path}")
                continue
            data = (bundle_dir / relative_path).read_bytes()
            if format_hash(sha256_bytes(data)) != format_hash(parse_hash(expected)):
                report.fail(f"payload file digest mismatch: {relative_path}")
                continue
            payload_meta = payload_event.get("payload_meta")
            if not isinstance(payload_meta, dict):
                report.fail(f"payload present for an event without payload_meta: {event_id}")
                continue
            if suffix == "ciphertext":
                if format_hash(sha256_bytes(data)) != normalize_hash(
                    str(payload_meta.get("ciphertext_hash", ""))
                ):
                    report.fail(f"ciphertext hash mismatch: {relative_path}")
                    continue
            elif suffix == "plaintext.json":
                try:
                    value = json.loads(data)
                    digest = format_hash(sha256_bytes(canonicalize(value)))
                except (json.JSONDecodeError, ValueError) as exc:
                    report.fail(f"plaintext payload is invalid: {relative_path} ({exc})")
                    continue
                if digest != normalize_hash(str(payload_meta.get("plaintext_hash", ""))):
                    report.fail(f"plaintext hash mismatch: {relative_path}")
                    continue
            else:
                report.fail(f"unknown payload file suffix: {relative_path}")
                continue
            covered.add(event_id)
            report.payloads += 1

        for event in events:
            event_id = event.get("event_id")
            if not isinstance(event_id, str) or event_id in covered:
                continue
            if not isinstance(event.get("payload_meta"), dict):
                continue
            if event.get("event_type") in TOMBSTONE_EVENTS:
                continue
            seq = event.get("seq")
            stream_id = event.get("stream_id")
            covered_by_tombstone = any(
                tomb.get("stream_id") == stream_id
                and isinstance(tomb.get("seq"), int)
                and isinstance(seq, int)
                and tomb["seq"] > seq
                for tomb in tombstones
            )
            if covered_by_tombstone:
                report.tombstones.append(event_id)
            else:
                report.fail(f"missing payload for event {event_id} and no tombstone covers it")
    else:
        report.warnings.append("bundle contains no payloads; payload hashes were not checked")

    report.ok = report.ok and not report.errors
    return report
