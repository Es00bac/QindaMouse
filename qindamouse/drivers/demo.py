"""In-memory driver for any spec: screenshots, UI tests, trying the app.

It never touches hardware, so it is exempt from the write gate.
"""
from __future__ import annotations

from ..diff import diff
from ..driver import Driver, WriteStep, register
from ..model import MouseConfig, default_config
from ..transport import RecordingTransport


@register
class DemoDriver(Driver):
    family = "demo"

    def __init__(self, spec, transport=None, gate=None, node=None,
                 config: MouseConfig | None = None):
        super().__init__(spec, transport or RecordingTransport(), gate, node)
        self.state = config.copy() if config else default_config(spec)
        self.state.info.setdefault("firmware", "demo")
        self.state.info.setdefault("demo", True)

    def read(self) -> MouseConfig:
        return self.state.copy()

    def plan(self, old, new):
        return [WriteStep("call", label=c.describe(self.spec), target="demo.apply",
                          args=(c.kind, c.profile, c.key)) for c in diff(old, new)]

    def warnings(self, old, new):
        """The real family driver's warnings (pure), so demos show them too."""
        from ..driver import driver_class
        try:
            real = driver_class(self.spec.family)
        except Exception:
            return []
        if real is DemoDriver:
            return []
        return real(self.spec, RecordingTransport()).warnings(old, new)

    def execute(self, steps, progress=None):
        raise NotImplementedError("use write(); the demo applies whole configs")

    def write(self, old, new, progress=None):
        steps = self.plan(old, new)
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
        self.state = new.copy()
        return steps

    def backup(self):
        return {"family": "demo", "config": self.state.to_dict()}

    def restore(self, image):
        from ..model import config_from_dict
        self.state = config_from_dict(image["config"])

    def status(self):
        return {"active_profile": self.state.active_profile, "battery": None}
