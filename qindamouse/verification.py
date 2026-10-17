"""Documented unresolved protocol problems, independent of hardware ownership.

``spec.driver.write_verification`` may block an actual unresolved protocol
problem. Missing hardware tests, an extra model review, or a native trace are
not problems by themselves: source analysis and offline checks are valid
verification. Trace-coverage notes belong in protocol documentation, not gates.
"""
from __future__ import annotations


def metadata_error(spec) -> str:
    if "write_verification" not in spec.driver:
        return ""
    proof = spec.driver["write_verification"]
    if not isinstance(proof, dict):
        return "write_verification must be an object"
    pending = proof.get("pending")
    if not isinstance(pending, list) or any(not isinstance(f, str) or not f for f in pending):
        return "write_verification.pending must be a list of feature IDs"
    if len(set(pending)) != len(pending):
        return "write_verification.pending contains duplicate feature IDs"
    unknown = [f for f in pending if f not in spec.windows]
    if unknown:
        return "write_verification.pending must name features in windows: " + ", ".join(unknown)
    reason = proof.get("reason", "")
    if not isinstance(reason, str) or (pending and not reason.strip()):
        return "write_verification.reason must explain pending protocol proof"
    return ""


def pending_features(spec) -> tuple[str, ...]:
    """Windows features with documented unresolved protocol problems."""
    if metadata_error(spec):
        return tuple(spec.windows)  # malformed synthetic specs fail closed too
    return tuple((spec.driver.get("write_verification") or {}).get("pending", ()))


def changed_features(old, new) -> frozenset[str]:
    """The protocol features an edit actually uses, for a scoped write check."""
    from .diff import diff
    features = set()
    for change in diff(old, new):
        if change.kind == "button":
            features.update(("buttons", "action:" + change.new.get("kind", "default")))
            if "@" in change.key:
                features.add("layers")
        elif change.kind == "zone":
            features.update(("lighting", "zone:" + change.key,
                             "lighting:" + change.new.mode))
        elif change.kind == "setting":
            features.add("setting:" + change.key)
        elif change.kind == "macro":
            features.add("macros")
        elif change.kind == "active-profile":
            features.add("profiles")
        elif change.kind == "dpi":
            features.add("dpi")
            if any(stage.y is not None and stage.y != stage.x for stage in change.new.stages):
                features.add("dpi-xy")
            before = change.old.stages if change.old is not None else []
            if [s.color for s in before] != [s.color for s in change.new.stages]:
                features.add("dpi-colors")
        else:
            features.add(change.kind)
    return frozenset(features)


def operation_features(op_id: str) -> frozenset[str]:
    aliases = {"pair": "pairing", "unpair": "pairing", "calibrate": "calibration",
               "surface-tuning": "calibration", "restore-profiles": "reset",
               "factory-reset": "reset"}
    return frozenset((aliases.get(op_id, op_id),))


def write_block_reason(spec, features=None) -> str:
    """A user-facing explanation, or empty when proof does not block writes."""
    problem = metadata_error(spec)
    if problem:
        return "Writes are unavailable: invalid protocol verification metadata. " + problem
    pending = pending_features(spec)
    affected = pending if features is None else tuple(f for f in pending if f in features)
    if affected:
        return "Writes are unavailable pending protocol verification. " + \
            spec.driver["write_verification"]["reason"].strip()
    return ""
