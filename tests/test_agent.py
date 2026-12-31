import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from agent.main import INSTRUCTIONS, agent
from agent.policy import (
    CONFIRM_TOOL_NAME,
    READ_TOOL_NAMES,
    connector_tool_id,
    decision_for_tool,
)
from agent.redaction import mask_lab_token
from app.extensions import db
from app.models import CatalogEntry
from tests.test_api import confirm, preview, product_item


def test_agents_sdk_is_pinned_to_12_series():
    assert version("mistralai-agents") == "1.2.1"


def test_agent_definition_loads_with_explicit_name_and_limits():
    assert agent.name == "lab-data-steward"
    assert agent.model == "mistral-large-4"
    assert agent.max_iterations == 16
    assert agent.permission_policy.default == "deny"
    assert agent.permission_mode == "auto"


def test_agents_cli_resolves_entrypoint_without_starting_a_session():
    executable = Path(sys.executable).with_name("agents")
    assert executable.is_file()
    root = Path(__file__).parents[1]
    result = subprocess.run(
        [str(executable), "info", "."],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "lab-data-steward" in result.stdout
    assert "sandbox          none" in result.stdout
    assert "lab-internal   run_as auto · auto_auth off" in result.stdout
    assert "anything else" in result.stdout
    assert "deny" in result.stdout


@pytest.mark.parametrize("tool_name", sorted(READ_TOOL_NAMES))
def test_reviewed_read_and_preview_tools_are_allowed(tool_name):
    assert decision_for_tool(connector_tool_id(tool_name)) == "allow"


def test_confirm_tool_asks_for_human_approval():
    assert decision_for_tool(connector_tool_id(CONFIRM_TOOL_NAME)) == "ask"


@pytest.mark.parametrize(
    "tool_id",
    [
        "client.run_typescript",
        "client.search_tool_functions",
        "file_system.bash",
        "builtin.auth.request_sign_in",
        "connector_lab-internal.create_order",
        "connector_lab-internal.update_grant",
        "connector_lab-internal.update_billing",
        "connector_lab-internal.write_sequence",
        "connector_other.search_catalog_entries",
        "connector_lab-internal.unknown_operation",
    ],
)
def test_unreviewed_tools_are_denied_even_with_approval(tool_id):
    assert decision_for_tool(tool_id) == "deny"


def test_lab_token_redaction_masks_secret_and_preserves_other_values():
    raw_token = "lab_abcdefghijklmnopqrstuvwxyz123456"
    masked = mask_lab_token("arguments", f"Authorization: {raw_token}")
    assert raw_token not in masked
    assert "[REDACTED]" in masked
    assert mask_lab_token("message", "Texte ordinaire") == "Texte ordinaire"
    assert mask_lab_token("count", 3) == 3


def test_instructions_require_separate_explicit_approval():
    assert "en français ou en anglais" in INSTRUCTIONS
    assert "attends un message explicite d’approbation dans un tour séparé" in INSTRUCTIONS
    assert "Ne confirme jamais directement après la prévisualisation" in INSTRUCTIONS
    assert "allow_conflicts: true" in INSTRUCTIONS
    assert "Benchling reste la référence pour les séquences" in INSTRUCTIONS
    assert "Tu ne traites jamais les commandes, les grants" in INSTRUCTIONS


def test_synthetic_agent_cannot_confirm_without_human_approval(app, client, editor_token):
    batch = preview(client, editor_token, [product_item()]).get_json()
    tool_id = connector_tool_id(CONFIRM_TOOL_NAME)
    decision = decision_for_tool(tool_id)
    assert decision == "ask"
    human_approval = False
    if decision == "allow" or human_approval:
        response = confirm(client, editor_token, batch)
    else:
        response = None
    assert response is None
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_synthetic_agent_confirms_only_after_human_approval(app, client, editor_token):
    batch = preview(client, editor_token, [product_item()]).get_json()
    tool_id = connector_tool_id(CONFIRM_TOOL_NAME)
    decision = decision_for_tool(tool_id)
    human_approval = True
    assert decision == "ask" and human_approval
    response = confirm(client, editor_token, batch)
    assert response.status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 1


def test_synthetic_agent_denied_tool_cannot_write_even_with_approval(app, client, editor_token):
    tool_id = "connector_lab-internal.create_order"
    human_approval = True
    decision = decision_for_tool(tool_id)
    response = None
    if decision == "allow" or (decision == "ask" and human_approval):
        response = preview(client, editor_token, [product_item()])
    assert decision == "deny"
    assert response is None
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
