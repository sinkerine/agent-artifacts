"""JSON schemas for agent-artifacts Hermes tools."""

UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

PUBLISH_SCHEMA = {
    "name": "artifact_publish",
    "description": (
        "Capture explicitly named files and publish an immutable HTML, React or Markdown revision. "
        "Returns Latest and pinned direct preview links."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "pattern": UUID_PATTERN},
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "kind": {"type": "string", "enum": ["html", "react", "markdown"]},
            "entrypoint": {"type": "string"},
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
        },
        "required": ["title", "kind", "entrypoint", "files"],
        "additionalProperties": False,
    },
}

LIST_SCHEMA = {
    "name": "artifact_list",
    "description": "List exact artifact revisions referenced in the active session, newest reference first.",
    "parameters": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
}

GET_SCHEMA = {
    "name": "artifact_get",
    "description": (
        "Read original sources of a session-referenced artifact; optionally restore bytes into a "
        "destination that does not exist."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "pattern": UUID_PATTERN},
            "revision": {"type": "integer", "minimum": 1},
            "restoreTo": {"type": "string", "minLength": 1},
        },
        "required": ["id"],
        "additionalProperties": False,
    },
}
