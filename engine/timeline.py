"""Timeline advancing switch. Independent of the perturbation queue."""

from __future__ import annotations

from engine.errors import EngineError
from engine.schema import is_iso8601, require_keys, require_object
from engine.store import now_iso, read_json


STOP_PAYLOAD_KEYS = ("boundary_time", "reason")


def default_state():
    return {
        "advancing": True,
        "stopped_at": None,
        "boundary_time": None,
        "reason": None,
        "history": [],
    }


def public_state(state):
    src = state if isinstance(state, dict) else {}
    history = src.get("history")
    if not isinstance(history, list):
        history = []
    return {
        "advancing": src.get("advancing") is not False,
        "stopped_at": src.get("stopped_at"),
        "boundary_time": src.get("boundary_time"),
        "reason": src.get("reason"),
        "history": list(history),
    }


def load_state(paths):
    """Return the advancing switch. A missing file is advancing=true.

    The default is not written. A file that exists must be a JSON object.
    """
    if not paths.timeline_state.is_file():
        return default_state()
    doc = read_json(paths.timeline_state)
    require_object(doc, "timeline_state", code="invalid_timeline")
    return public_state(doc)


def is_stopped(state):
    return state.get("advancing") is False


def require_advancing(paths):
    """Fail `timeline_stopped` when the switch is off. Missing file is on."""
    state = load_state(paths)
    if not is_stopped(state):
        return state
    detail = state.get("boundary_time") or state.get("reason") or ""
    raise EngineError("timeline_stopped", detail)


def validate_stop_payload(payload):
    require_object(payload, "timeline stop payload", code="invalid_timeline")
    require_keys(
        payload,
        STOP_PAYLOAD_KEYS,
        "timeline stop payload",
        code="invalid_timeline",
    )
    extra = sorted(k for k in payload if k not in STOP_PAYLOAD_KEYS)
    if extra:
        raise EngineError(
            "invalid_timeline",
            "timeline stop payload unexpected fields: %s" % ", ".join(extra),
        )
    boundary_time = payload["boundary_time"]
    if not is_iso8601(boundary_time):
        raise EngineError(
            "invalid_timeline",
            "boundary_time must be an ISO-8601 string",
        )
    reason = payload["reason"]
    if not isinstance(reason, str) or not reason.strip():
        raise EngineError("invalid_timeline", "reason must be a non-empty string")
    return boundary_time, reason


def plan_stop(state, boundary_time, reason, at=None):
    """Return the next state for `timeline stop`. Does not write.

    `stopped_at` and history `at` are the engine clock (`now_iso()`),
    not `boundary_time`. A second stop raises `timeline_already_stopped`
    and leaves the first boundary_time and reason untouched.
    """
    if is_stopped(state):
        raise EngineError(
            "timeline_already_stopped",
            "timeline is already stopped at %s" % (state.get("boundary_time") or ""),
        )
    at = at or now_iso()
    next_state = public_state(state)
    next_state["advancing"] = False
    next_state["stopped_at"] = at
    next_state["boundary_time"] = boundary_time
    next_state["reason"] = reason
    next_state["history"] = list(next_state["history"])
    next_state["history"].append(
        {
            "action": "stop",
            "at": at,
            "boundary_time": boundary_time,
            "reason": reason,
        }
    )
    return next_state


def plan_resume(state, at=None):
    """Return the next state for `timeline resume`. Does not write.

    Clears stopped_at, boundary_time, and reason. History is kept and
    a resume row is appended. Resume when not stopped is
    `timeline_not_stopped`.
    """
    if not is_stopped(state):
        raise EngineError("timeline_not_stopped", "timeline is not stopped")
    at = at or now_iso()
    next_state = public_state(state)
    next_state["history"] = list(next_state["history"])
    next_state["history"].append(
        {
            "action": "resume",
            "at": at,
            "boundary_time": None,
            "reason": None,
        }
    )
    next_state["advancing"] = True
    next_state["stopped_at"] = None
    next_state["boundary_time"] = None
    next_state["reason"] = None
    return next_state
