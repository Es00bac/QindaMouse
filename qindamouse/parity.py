"""Windows parity: what a model's vendor software offers that QindaMouse lacks.

A spec's ``windows`` list names every feature the vendor's Windows software
has for that model (``model.WINDOWS_FEATURES``, plus "action:<kind>",
"setting:<id>", "lighting:<mode>" and "zone:<id>" items). ``gaps`` compares
it with what the spec and its driver provide. A model is fully supported only
when nothing is missing.
"""
from __future__ import annotations

from . import actions as act
from .driver import NotSupported, driver_class
from .model import WINDOWS_FEATURES, DeviceSpec
from .verification import pending_features


def provided(spec: DeviceSpec, features=frozenset()) -> set[str]:
    """The parity features ``spec`` (and its driver's ``features``) cover."""
    have = set(features)
    if spec.actions:
        have.add("buttons")
        have |= {f"action:{kind}" for kind in spec.actions}
    if spec.macros is not None:
        have.add("macros")
        if spec.macros.name_length:
            have.add("setting:macro-names")   # the macro editor names slots in the firmware
    if spec.dpi is not None:
        have.add("dpi")
        if spec.dpi.per_axis:
            have.add("dpi-xy")
        if spec.dpi.stage_colors:
            have.add("dpi-colors")
    if spec.polling:
        have.add("polling")
    if spec.zones:
        have.add("lighting")
        have |= {f"zone:{z.id}" for z in spec.zones}
        have |= {f"lighting:{mode}" for z in spec.zones for mode in z.modes}
    if spec.profiles > 1:
        have.add("profiles")
    if spec.layers:
        have.add("layers")
    have |= {f"setting:{s.id}" for s in spec.settings}
    if spec.factory:
        have.add("reset")
    # What the vendors' Windows software runs on the host, QindaMouse's input
    # service runs for every mouse (qindamouse/service.py): host macros are
    # recorded in the window and played by input.engine, per-application
    # profiles follow the focused window and can switch the onboard profile,
    # and the host-only action kinds (text, command, host-macro) are performed
    # there too. They need nothing from the firmware, so they count for any
    # model whose Windows software offers them.
    have.add("software-macros")
    have.add("app-profiles")
    have |= {f"action:{kind}" for kind in act.ACTION_KINDS if act.host_only(kind)}
    try:
        have -= getattr(driver_class(spec.family), "unavailable_features", frozenset())
    except NotSupported:
        pass
    return have


def driver_features(spec: DeviceSpec) -> frozenset:
    try:
        return driver_class(spec.family).features
    except NotSupported:
        return frozenset()


def gaps(spec: DeviceSpec) -> list[str] | None:
    """The spec's Windows features QindaMouse does not cover, in spec order;
    None when the model's Windows software has not been audited yet."""
    if not spec.windows:
        return None
    have = provided(spec, driver_features(spec))
    pending = set(pending_features(spec))
    return [f for f in spec.windows if f not in have or f in pending]


def label(spec: DeviceSpec, feature: str) -> str:
    """Plain words for one parity feature."""
    head, _, item = feature.partition(":")
    if not item:
        return WINDOWS_FEATURES.get(head, head)
    if head == "action":
        kind = act.ACTION_KINDS.get(item)
        return f"{kind.label} bindings" if kind else f"{item.replace('-', ' ')} bindings"
    if head == "setting":
        try:
            return spec.setting(item).label
        except KeyError:
            return item.replace("-", " ").capitalize()
    if head == "lighting":
        return f"{item.replace('-', ' ')} lighting effect"
    return f"{item.replace('-', ' ')} lighting zone"
