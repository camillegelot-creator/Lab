import os
from pathlib import Path

from mistralai.agents import agents

from .policy import CONNECTOR_NAME, build_permission_policy
from .redaction import REDACTION

INSTRUCTIONS = Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")


def build_agent():
    return agents.Agent(
        name="lab-data-steward",
        model=os.environ.get("LAB_AGENT_MODEL", "mistral-large-4"),
        description="Ajoute et met à jour les données Lab après prévalidation humaine.",
        instructions=INSTRUCTIONS,
        max_iterations=16,
        connectors=[
            agents.connector(
                CONNECTOR_NAME,
                run_as="auto",
                auto_auth=False,
            )
        ],
        environment=agents.NoSandbox(),
        builtins=agents.Builtins(
            skills=False,
            subagents=False,
            programmatic_tool_calling=True,
            background_processes=False,
        ),
        permission_policy=build_permission_policy(),
        redaction=REDACTION,
    )


agent = build_agent()
