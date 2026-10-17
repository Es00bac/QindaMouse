"""Bundled drivers; importing this package registers them.

Each chip family is one module. A module whose optional dependency is
missing (dbus for the bridges) must still import and fail at ``open``.
"""
from . import areson, demo, holtek  # noqa: F401
