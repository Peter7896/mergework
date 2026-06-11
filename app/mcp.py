from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.ledger.service import LedgerError

MCPToolHandler = Callable[[str, str, dict[str, Any]], str | dict[str, Any]]
MCP_PROTOCOL_VERSION = "2025-06-18"
MCP_SERVER_INFO = {"name": "mergework", "version": "0.1.0"}


def _object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": True,
        "properties": properties,
    }


MRWK_AMOUNT_SCHEMA = {
    "type": "string",
    "description": "Decimal MRWK amount.",
}

BOUNTY_SCHEMA = _object_schema(
    {
        "id": {"type": "integer", "minimum": 1},
        "repo": {"type": "string"},
        "issue_number": {"type": "integer", "minimum": 1},
        "issue_url": {"type": "string", "format": "uri"},
        "title": {"type": "string"},
        "reward_mrwk": MRWK_AMOUNT_SCHEMA,
        "max_awards": {"type": "integer", "minimum": 1},
        "awards_paid": {"type": "integer", "minimum": 0},
        "awards_remaining": {"type": "integer", "minimum": 0},
        "effective_awards_remaining": {"type": "integer", "minimum": 0},
        "availability_state": {"type": "string"},
        "submission_requirements": {
            "type": "object",
            "additionalProperties": True,
        },
        "status": {"type": "string"},
        "acceptance": {"type": "string"},
    }
)

BOUNTY_LIST_SCHEMA = {"type": "array", "items": BOUNTY_SCHEMA}

BOUNTY_ATTEMPT_SCHEMA = _object_schema(
    {
        "id": {"type": "integer", "minimum": 1},
        "bounty_id": {"type": "integer", "minimum": 1},
        "submitter_account": {"type": "string"},
        "source_url": {"type": "string", "nullable": True},
        "status": {"type": "string"},
        "expires_at": {"type": "string"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
    }
)

BOUNTY_ATTEMPT_LIST_SCHEMA = _object_schema(
    {
        "bounty_id": {"type": "integer", "minimum": 1},
        "issue_number": {"type": "integer", "minimum": 1},
        "status": {"type": "string"},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "attempts": {"type": "array", "items": BOUNTY_ATTEMPT_SCHEMA},
    }
)

WALLET_SCHEMA = _object_schema(
    {
        "address": {"type": "string"},
        "public_key_hex": {"type": "string"},
        "label": {"type": "string", "nullable": True},
        "github_login": {"type": "string", "nullable": True},
        "balance_mrwk": MRWK_AMOUNT_SCHEMA,
        "nonce": {"type": "integer", "minimum": 0},
        "next_nonce": {"type": "integer", "minimum": 1},
        "created_at": {"type": "string"},
    }
)

WALLET_TRANSFER_SCHEMA = _object_schema(
    {
        "hash": {"type": "string"},
        "type": {"type": "string"},
        "ledger_sequence": {"type": "integer", "minimum": 1},
        "from_address": {"type": "string"},
        "to_address": {"type": "string"},
        "amount_mrwk": MRWK_AMOUNT_SCHEMA,
        "nonce": {"type": "integer", "minimum": 1},
        "memo": {"type": "string", "nullable": True},
        "created_at": {"type": "string"},
    }
)

LEDGER_ENTRY_SCHEMA = _object_schema(
    {
        "sequence": {"type": "integer", "minimum": 1},
        "type": {"type": "string"},
        "from": {"type": "string", "nullable": True},
        "to": {"type": "string"},
        "amount_mrwk": MRWK_AMOUNT_SCHEMA,
        "reference": {"type": "string", "nullable": True},
        "previous_hash": {"type": "string", "nullable": True},
        "entry_hash": {"type": "string"},
        "proof_hash": {"type": "string", "nullable": True},
        "created_at": {"type": "string"},
    }
)

PROOF_SCHEMA = _object_schema(
    {
        "hash": {"type": "string"},
        "kind": {"type": "string"},
        "ledger_sequence": {"type": "integer", "minimum": 1},
        "bounty_id": {"type": "integer", "nullable": True},
        "submission_id": {"type": "integer", "nullable": True},
        "created_at": {"type": "string"},
        "proof": {"type": "object", "additionalProperties": True},
    }
)

WORK_PROOF_GUIDANCE_SCHEMA = _object_schema(
    {
        "bounty_id": {"type": "integer", "nullable": True},
        "issue_number": {"type": "integer", "nullable": True},
        "status": {"type": "string"},
        "availability": {"type": "string"},
        "can_submit": {"type": "boolean"},
        "repository": {"type": "string", "nullable": True},
        "issue_url": {"type": "string", "nullable": True},
        "title": {"type": "string", "nullable": True},
        "reward_mrwk": MRWK_AMOUNT_SCHEMA,
        "available_mrwk": MRWK_AMOUNT_SCHEMA,
        "submission_requirements": {
            "type": "object",
            "additionalProperties": True,
        },
        "safety_rules": {"type": "array", "items": {"type": "string"}},
    }
)

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_bounties",
        "description": (
            "List MRWK bounties with optional status, q, sort, limit, and availability filters"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["open", "paid", "closed"],
                    "default": "open",
                    "description": "Bounty status filter.",
                },
                "q": {
                    "type": "string",
                    "maxLength": 500,
                    "description": "Optional bounty text or issue-number search.",
                },
                "sort": {
                    "type": "string",
                    "enum": ["newest", "reward"],
                    "default": "newest",
                    "description": "Sort order for returned bounties.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 25,
                    "description": "Maximum number of bounties to return.",
                },
                "availability": {
                    "type": "string",
                    "enum": ["all", "effectively_open"],
                    "default": "all",
                    "description": "Optional effective availability filter.",
                },
            },
            "additionalProperties": False,
        },
        "outputSchema": BOUNTY_LIST_SCHEMA,
    },
    {
        "name": "get_bounty",
        "description": (
            "Get a bounty by internal id or bounty_id alias, or by GitHub issue_number "
            "with optional repo, optionally with accepted awards"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Internal MRWK bounty id. Use one bounty selector.",
                },
                "bounty_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Alias for the internal MRWK bounty id.",
                },
                "issue_number": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "GitHub issue number for an MRWK bounty.",
                },
                "repo": {
                    "type": "string",
                    "maxLength": 200,
                    "description": "Optional owner/name repository scope for issue_number lookups.",
                },
                "include_awards": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include accepted award records in the bounty payload.",
                },
            },
            "oneOf": [
                {"required": ["id"]},
                {"required": ["bounty_id"]},
                {"required": ["issue_number"]},
            ],
            "dependentRequired": {"repo": ["issue_number"]},
            "additionalProperties": False,
        },
        "outputSchema": BOUNTY_SCHEMA,
    },
    {
        "name": "list_bounty_attempts",
        "description": (
            "List advisory active-attempt reservations for a bounty by internal bounty_id "
            "(or id alias), or by GitHub issue_number with optional repo"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Alias for the internal MRWK bounty id.",
                },
                "bounty_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Internal MRWK bounty id.",
                },
                "issue_number": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "GitHub issue number for an MRWK bounty.",
                },
                "repo": {
                    "type": "string",
                    "maxLength": 200,
                    "description": "Optional owner/name repository scope for issue_number lookups.",
                },
                "include_expired": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include expired advisory attempts as well as active ones.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 25,
                    "description": "Maximum attempt records to return.",
                },
            },
            "oneOf": [
                {"required": ["id"]},
                {"required": ["bounty_id"]},
                {"required": ["issue_number"]},
            ],
            "dependentRequired": {"repo": ["issue_number"]},
            "additionalProperties": False,
        },
        "outputSchema": BOUNTY_ATTEMPT_LIST_SCHEMA,
    },
    {
        "name": "get_balance",
        "description": "Get an account balance",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "Account selector such as github:<login>, treasury:mrwk, "
                        "reserve:bounty:<id>, or an mrwk1 wallet address."
                    ),
                },
            },
            "required": ["account"],
            "additionalProperties": False,
        },
    },
    {
        "name": "register_wallet",
        "description": "Register an MRWK wallet public key",
        "outputSchema": WALLET_SCHEMA,
    },
    {
        "name": "get_wallet",
        "description": "Get an MRWK wallet by address",
        "inputSchema": {
            "type": "object",
            "properties": {
                "address": {
                    "type": "string",
                    "pattern": "^[mM][rR][wW][kK]1[0-9a-fA-F]{40}$",
                    "description": "MRWK wallet address, using the mrwk1 prefix and 40 hex chars.",
                },
            },
            "required": ["address"],
            "additionalProperties": False,
        },
        "outputSchema": WALLET_SCHEMA,
    },
    {
        "name": "submit_wallet_transfer",
        "description": "Submit a signed MRWK wallet transfer",
        "outputSchema": WALLET_TRANSFER_SCHEMA,
    },
    {
        "name": "get_ledger_entry",
        "description": "Get a ledger entry",
        "outputSchema": LEDGER_ENTRY_SCHEMA,
    },
    {
        "name": "get_proof",
        "description": "Get a public proof by hash",
        "outputSchema": PROOF_SCHEMA,
    },
    {
        "name": "submit_work_proof",
        "description": (
            "Return submission instructions for bounty_id or issue_number, optionally "
            "scoping issue_number by repo, with text or json format"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "bounty_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Internal MRWK bounty id. Use either bounty_id or issue_number.",
                },
                "issue_number": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "GitHub issue number for an MRWK bounty. "
                        "Use either issue_number or bounty_id."
                    ),
                },
                "repo": {
                    "type": "string",
                    "maxLength": 200,
                    "description": "Optional owner/name repository scope for issue_number lookups.",
                },
                "format": {
                    "type": "string",
                    "enum": ["text", "json"],
                    "default": "text",
                    "description": "Use json for machine-readable structuredContent guidance.",
                },
            },
            "additionalProperties": False,
            "allOf": [
                {"not": {"required": ["bounty_id", "issue_number"]}},
                {
                    "if": {"required": ["repo"]},
                    "then": {
                        "required": ["issue_number"],
                        "not": {"required": ["bounty_id"]},
                    },
                },
                {"if": {"required": ["bounty_id"]}, "then": {"not": {"required": ["repo"]}}},
            ],
        },
        "outputSchema": WORK_PROOF_GUIDANCE_SCHEMA,
    },
]


def _jsonrpc_error(response_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": response_id, "error": {"code": code, "message": message}}


def _initialize_response(response_id: Any, params: Any) -> dict[str, Any]:
    protocol_version = MCP_PROTOCOL_VERSION
    if (
        isinstance(params, dict)
        and isinstance(params.get("protocolVersion"), str)
        and params["protocolVersion"] == MCP_PROTOCOL_VERSION
    ):
        protocol_version = params["protocolVersion"]
    return {
        "jsonrpc": "2.0",
        "id": response_id,
        "result": {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": MCP_SERVER_INFO,
        },
    }


def _structured_json_payload(text: str) -> dict[str, Any] | list[Any] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, (dict, list)):
        return payload
    return None


def _tool_result_response(response_id: Any, tool_result: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(tool_result, dict):
        return {
            "jsonrpc": "2.0",
            "id": response_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(tool_result)}],
                "structuredContent": tool_result,
            },
        }
    structured_payload = _structured_json_payload(tool_result)
    if structured_payload is not None:
        return {
            "jsonrpc": "2.0",
            "id": response_id,
            "result": {
                "content": [{"type": "text", "text": tool_result}],
                "structuredContent": structured_payload,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": response_id,
        "result": {"content": [{"type": "text", "text": tool_result}]},
    }


async def handle_mcp_request(
    request: Request, database_url: str, call_tool: MCPToolHandler
) -> dict[str, Any] | JSONResponse:
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(_jsonrpc_error(None, -32700, "parse error"), status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse(_jsonrpc_error(None, -32600, "invalid request"), status_code=400)

    response_id = payload.get("id")
    method = payload.get("method")
    if method == "initialize":
        return _initialize_response(response_id, payload.get("params"))

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": response_id, "result": {"tools": MCP_TOOLS}}

    if method != "tools/call":
        return _jsonrpc_error(response_id, -32601, "unknown method")

    params = payload.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _jsonrpc_error(response_id, -32602, "invalid params")

    name = params.get("name")
    args = params.get("arguments", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return _jsonrpc_error(response_id, -32602, "invalid params")
    if not isinstance(name, str):
        return _jsonrpc_error(response_id, -32602, "tool name is required")

    try:
        tool_result = call_tool(database_url, name, args)
    except (KeyError, TypeError, ValueError, LedgerError, HTTPException):
        return _jsonrpc_error(response_id, -32602, "invalid tool arguments")

    return _tool_result_response(response_id, tool_result)
