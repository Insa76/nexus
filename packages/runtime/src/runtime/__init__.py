"""Runtime package public API.

The Runtime class is imported lazily so lightweight persistence modules can
be used without eagerly loading every Windows adapter/provider dependency.
"""

__all__ = ["Runtime"]


def __getattr__(name: str):
    if name == "Runtime":
        from runtime.runtime import Runtime
        return Runtime
    raise AttributeError(name)
