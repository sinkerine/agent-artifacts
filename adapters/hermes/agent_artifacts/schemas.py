"""JSON schemas for agent-artifacts Hermes tools."""

UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

PUBLISH_SCHEMA = {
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
}

LIST_SCHEMA = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

GET_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": UUID_PATTERN},
        "revision": {"type": "integer", "minimum": 1},
        "restoreTo": {"type": "string", "minLength": 1},
    },
    "required": ["id"],
    "additionalProperties": False,
}
