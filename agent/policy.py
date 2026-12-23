from fnmatch import fnmatchcase

from mistralai.agents import agents

CONNECTOR_NAME = "lab-internal"
READ_TOOL_NAMES = frozenset(
    {
        "search_catalog_entries",
        "search_protocols",
        "search_storage_locations",
        "search_physical_units",
        "preview_agent_import",
        "get_agent_import",
    }
)
CONFIRM_TOOL_NAME = "confirm_agent_import"


def connector_tool_id(tool_name, connector_name=CONNECTOR_NAME):
    return f"connector_{connector_name}.{tool_name}"


POLICY_RULES = (
    (tuple(connector_tool_id(name) for name in sorted(READ_TOOL_NAMES)), "allow"),
    ((connector_tool_id(CONFIRM_TOOL_NAME),), "ask"),
)


def decision_for_tool(tool_id):
    for patterns, decision in POLICY_RULES:
        if any(fnmatchcase(tool_id, pattern) for pattern in patterns):
            return decision
    return "deny"


def build_permission_policy():
    return agents.PermissionPolicy(
        default="deny",
        rules=[
            agents.PermissionRule(tools=list(patterns), decision=decision)
            for patterns, decision in POLICY_RULES
        ],
    )
