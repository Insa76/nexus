"""Engine package public API with lazy loading.

Capability-router consumers can import the router without eagerly loading
Windows adapters and the full runtime dependency graph.
"""

__all__ = ["Engine"]


def __getattr__(name: str):
    if name == "Engine":
        from engine.engine import Engine
        return Engine
    raise AttributeError(name)