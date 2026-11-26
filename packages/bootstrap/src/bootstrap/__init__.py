"""Bootstrap public API with lazy entry-point loading."""

from .reminder_scheduler import ReminderScheduler

__all__ = ["main", "ReminderScheduler"]


def __getattr__(name: str):
    if name == "main":
        from bootstrap.bootstrap import main
        return main
    raise AttributeError(name)