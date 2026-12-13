"""Nous Research Hermes Agent plugin entrypoint for agent-artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .schemas import GET_SCHEMA, LIST_SCHEMA, PUBLISH_SCHEMA
from .tools import ArtifactPluginHandlers


def _find_skill_md() -> Path | None:
    here = Path(__file__).resolve().parent
    packaged = here / "skills" / "agent-artifacts" / "SKILL.md"
    if packaged.is_file():
        return packaged
    repo_relative = here.parents[2] / "skills" / "agent-artifacts" / "SKILL.md"
    if repo_relative.is_file():
        return repo_relative
    return None


def register(ctx: Any) -> ArtifactPluginHandlers:
    """Register agent-artifacts tools, hook, command, and shared skill on Hermes ctx."""
    handlers = ArtifactPluginHandlers(ctx)

    ctx.register_tool(
        name="artifact_publish",
        toolset="agent-artifacts",
        schema=PUBLISH_SCHEMA,
        handler=handlers.artifact_publish,
        description=(
            "Capture explicitly named files and publish an immutable HTML, React or Markdown revision. "
            "Returns Latest and pinned direct preview links."
        ),
    )
    ctx.register_tool(
        name="artifact_list",
        toolset="agent-artifacts",
        schema=LIST_SCHEMA,
        handler=handlers.artifact_list,
        description="List exact artifact revisions referenced in the active session, newest reference first.",
    )
    ctx.register_tool(
        name="artifact_get",
        toolset="agent-artifacts",
        schema=GET_SCHEMA,
        handler=handlers.artifact_get,
        description=(
            "Read original sources of a session-referenced artifact; optionally restore bytes into a "
            "destination that does not exist."
        ),
    )
    ctx.register_hook("pre_llm_call", handlers.pre_llm_call)
    ctx.register_command(
        "artifacts",
        handler=handlers.artifacts_command,
        description="Print the artifact gallery or a session-referenced pinned link",
        args_hint="[artifact-id]",
    )

    skill_md = _find_skill_md()
    if skill_md is not None and hasattr(ctx, "register_skill"):
        ctx.register_skill("agent-artifacts", str(skill_md))

    return handlers
