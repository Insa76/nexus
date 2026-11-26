from types import SimpleNamespace

from server import NexusHandler


def test_build_trace_includes_full_cognitive_cycle():
    entries = [
        SimpleNamespace(type="user_request", data={"text": "Hola"}),
        SimpleNamespace(type="cognitive_context", data={"recent": []}),
        SimpleNamespace(type="intent", data={"action": "conversation"}),
        SimpleNamespace(type="decision", data={"selected_action": "respond"}),
        SimpleNamespace(type="objective", data={"description": "Responder"}),
        SimpleNamespace(type="plan", data={"steps": []}),
        SimpleNamespace(type="plan_final", data={"steps": []}),
        SimpleNamespace(type="cognitive_capability", data={"capability": "memory"}),
        SimpleNamespace(type="cognitive_capability_result", data={"result": "ok"}),
        SimpleNamespace(type="verification", data={"verified": True}),
        SimpleNamespace(type="execution_result", data={"success": True, "message": "Listo"}),
    ]

    trace = NexusHandler._build_trace(None, entries)

    assert trace["request"]["text"] == "Hola"
    assert trace["context"] == {"recent": []}
    assert trace["intent"]["action"] == "conversation"
    assert trace["decision"]["selected_action"] == "respond"
    assert trace["plan_final"] == {"steps": []}
    assert trace["capability_result"]["result"] == "ok"
    assert trace["verification"]["verified"] is True
    assert trace["result"]["success"] is True
    assert trace["error"] is None


def test_build_trace_preserves_error_when_cycle_fails():
    error = {"message": "permission denied"}
    entries = [SimpleNamespace(type="error", data=error)]

    trace = NexusHandler._build_trace(None, entries)

    assert trace["error"] == error
