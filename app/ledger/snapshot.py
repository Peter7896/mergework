from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger.service import (
    GENESIS_SUPPLY_MICRO,
    canonical_json,
    verify_hash_chain,
    verify_supply_conservation,
)
from app.models import LedgerEntry

LEDGER_SNAPSHOT_SCHEMA = "mergework.ledger_snapshot.v1"
LEDGER_SNAPSHOT_SCHEMA_VERSION = 1
LEDGER_SNAPSHOT_ACCOUNT_MERKLE_SCHEMA = "mergework.ledger_snapshot.account_merkle.v1"
LEDGER_SNAPSHOT_ACCOUNT_PROOF_SCHEMA = "mergework.ledger_snapshot.account_proof.v1"
LEDGER_SNAPSHOT_MERKLE_ALGORITHM = "sha256-tagged-canonical-json-v1"
PROPOSAL_VALIDATION_EXPLANATION = (
    "Snapshot verification covers committed ledger entries, the ledger hash chain, "
    "and fixed-supply conservation. It does not replay every historical treasury "
    "proposal, challenge, or governance rule, and it does not treat pending proposals "
    "as committed ledger state."
)

LEDGER_SNAPSHOT_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": LEDGER_SNAPSHOT_SCHEMA,
    "type": "object",
    "required": [
        "schema",
        "schema_version",
        "generated_at",
        "source",
        "proposal_validation",
        "ledger_anchor",
        "genesis_supply_microunits",
        "accounts",
        "totals",
        "verification",
        "account_merkle",
    ],
    "properties": {
        "schema": {"const": LEDGER_SNAPSHOT_SCHEMA},
        "schema_version": {"const": LEDGER_SNAPSHOT_SCHEMA_VERSION},
        "generated_at": {"type": "string"},
        "source": {
            "type": "object",
            "required": ["mode", "host"],
            "properties": {
                "mode": {"type": "string"},
                "host": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "proposal_validation": {
            "type": "object",
            "required": ["status", "explanation"],
            "properties": {
                "status": {"const": "partial"},
                "explanation": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "ledger_anchor": {
            "type": "object",
            "required": ["latest_sequence", "latest_entry_hash"],
            "properties": {
                "latest_sequence": {"type": "integer"},
                "latest_entry_hash": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "genesis_supply_microunits": {"type": "integer"},
        "accounts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["account", "balance_microunits"],
                "properties": {
                    "account": {"type": "string"},
                    "balance_microunits": {"type": "integer"},
                },
                "additionalProperties": False,
            },
        },
        "totals": {
            "type": "object",
            "required": [
                "credited_microunits",
                "debited_microunits",
                "net_supply_microunits",
            ],
            "properties": {
                "credited_microunits": {"type": "integer"},
                "debited_microunits": {"type": "integer"},
                "net_supply_microunits": {"type": "integer"},
            },
            "additionalProperties": False,
        },
        "verification": {
            "type": "object",
            "required": ["hash_chain_ok", "supply_conservation_ok"],
            "properties": {
                "hash_chain_ok": {"type": "boolean"},
                "supply_conservation_ok": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "account_merkle": {
            "type": "object",
            "required": [
                "schema",
                "schema_version",
                "algorithm",
                "leaf_count",
                "accounts_root_hash",
                "root_hash",
                "ledger_anchor",
            ],
            "properties": {
                "schema": {"const": LEDGER_SNAPSHOT_ACCOUNT_MERKLE_SCHEMA},
                "schema_version": {"const": 1},
                "algorithm": {"const": LEDGER_SNAPSHOT_MERKLE_ALGORITHM},
                "leaf_count": {"type": "integer"},
                "accounts_root_hash": {"type": "string"},
                "root_hash": {"type": "string"},
                "ledger_anchor": {
                    "type": "object",
                    "required": ["latest_sequence", "latest_entry_hash"],
                    "properties": {
                        "latest_sequence": {"type": "integer"},
                        "latest_entry_hash": {"type": ["string", "null"]},
                    },
                    "additionalProperties": False,
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


def ledger_snapshot(
    session: Session,
    *,
    generated_at: datetime | None = None,
    source_mode: str = "database",
    source_host: str | None = None,
) -> dict[str, Any]:
    generated = generated_at or datetime.now(UTC)
    entries = list(session.scalars(select(LedgerEntry).order_by(LedgerEntry.sequence)).all())
    latest_entry = entries[-1] if entries else None
    totals = _ledger_totals(entries)
    accounts = _account_balances(entries)
    ledger_anchor = {
        "latest_sequence": latest_entry.sequence if latest_entry else 0,
        "latest_entry_hash": latest_entry.entry_hash if latest_entry else None,
    }
    return {
        "schema": LEDGER_SNAPSHOT_SCHEMA,
        "schema_version": LEDGER_SNAPSHOT_SCHEMA_VERSION,
        "generated_at": _utc_timestamp(generated),
        "source": {
            "mode": source_mode,
            "host": source_host,
        },
        "proposal_validation": {
            "status": "partial",
            "explanation": PROPOSAL_VALIDATION_EXPLANATION,
        },
        "ledger_anchor": ledger_anchor,
        "genesis_supply_microunits": GENESIS_SUPPLY_MICRO,
        "accounts": accounts,
        "totals": totals,
        "verification": {
            "hash_chain_ok": verify_hash_chain(session),
            "supply_conservation_ok": verify_supply_conservation(session),
        },
        "account_merkle": account_merkle_summary(accounts, ledger_anchor),
    }


def ledger_snapshot_json(snapshot: dict[str, Any]) -> str:
    return canonical_json(snapshot) + "\n"


def ledger_snapshot_schema_json() -> str:
    return (
        json.dumps(
            LEDGER_SNAPSHOT_JSON_SCHEMA,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        + "\n"
    )


def account_merkle_summary(
    accounts: list[dict[str, Any]],
    ledger_anchor: dict[str, Any],
) -> dict[str, Any]:
    accounts_root_hash = _account_tree_root(accounts)
    return {
        "schema": LEDGER_SNAPSHOT_ACCOUNT_MERKLE_SCHEMA,
        "schema_version": 1,
        "algorithm": LEDGER_SNAPSHOT_MERKLE_ALGORITHM,
        "leaf_count": len(accounts),
        "accounts_root_hash": accounts_root_hash,
        "root_hash": _root_hash(
            accounts_root_hash=accounts_root_hash,
            leaf_count=len(accounts),
            ledger_anchor=ledger_anchor,
        ),
        "ledger_anchor": _normalized_ledger_anchor(ledger_anchor),
    }


def account_balance_proof(snapshot: dict[str, Any], account: str) -> dict[str, Any]:
    accounts = _normalized_accounts(snapshot["accounts"])
    ledger_anchor = _normalized_ledger_anchor(snapshot["ledger_anchor"])
    match = next(
        ((index, row) for index, row in enumerate(accounts) if row["account"] == account),
        None,
    )
    if match is None:
        raise ValueError("account is not present in snapshot")
    index, row = match
    levels = _account_tree_levels(accounts)
    siblings: list[dict[str, str]] = []
    node_index = index
    for level in levels[:-1]:
        sibling_index = node_index - 1 if node_index % 2 else node_index + 1
        if sibling_index < len(level):
            siblings.append(
                {
                    "position": "left" if sibling_index < node_index else "right",
                    "hash": level[sibling_index],
                }
            )
        node_index //= 2
    accounts_root_hash = levels[-1][0] if levels else _empty_accounts_hash()
    return {
        "schema": LEDGER_SNAPSHOT_ACCOUNT_PROOF_SCHEMA,
        "schema_version": 1,
        "algorithm": LEDGER_SNAPSHOT_MERKLE_ALGORITHM,
        "account": row["account"],
        "balance_microunits": row["balance_microunits"],
        "leaf_index": index,
        "leaf_count": len(accounts),
        "siblings": siblings,
        "accounts_root_hash": accounts_root_hash,
        "root_hash": _root_hash(
            accounts_root_hash=accounts_root_hash,
            leaf_count=len(accounts),
            ledger_anchor=ledger_anchor,
        ),
        "ledger_anchor": ledger_anchor,
    }


def verify_account_balance_proof(proof: dict[str, Any]) -> bool:
    try:
        if proof["schema"] != LEDGER_SNAPSHOT_ACCOUNT_PROOF_SCHEMA:
            return False
        if proof["schema_version"] != 1:
            return False
        if proof["algorithm"] != LEDGER_SNAPSHOT_MERKLE_ALGORITHM:
            return False
        account = _validate_account(proof["account"])
        balance_microunits = _validate_microunits(proof["balance_microunits"])
        leaf_index = proof["leaf_index"]
        leaf_count = proof["leaf_count"]
        if not isinstance(leaf_index, int) or not isinstance(leaf_count, int):
            return False
        if leaf_index < 0 or leaf_count <= leaf_index:
            return False
        ledger_anchor = _normalized_ledger_anchor(proof["ledger_anchor"])
        current_hash = _leaf_hash(account, balance_microunits)
        node_index = leaf_index
        width = leaf_count
        for sibling in proof["siblings"]:
            sibling_hash = _validate_hash(sibling["hash"])
            position = sibling["position"]
            if position == "left":
                if node_index % 2 == 0:
                    return False
                current_hash = _node_hash(sibling_hash, current_hash)
            elif position == "right":
                if node_index % 2 != 0 or node_index + 1 >= width:
                    return False
                current_hash = _node_hash(current_hash, sibling_hash)
            else:
                return False
            node_index //= 2
            width = (width + 1) // 2
        return current_hash == _validate_hash(proof["accounts_root_hash"]) and proof[
            "root_hash"
        ] == _root_hash(
            accounts_root_hash=current_hash,
            leaf_count=leaf_count,
            ledger_anchor=ledger_anchor,
        )
    except (KeyError, TypeError, ValueError):
        return False


def _ledger_totals(entries: list[LedgerEntry]) -> dict[str, int]:
    credited_microunits = sum(entry.amount_microunits for entry in entries)
    debited_microunits = sum(
        entry.amount_microunits for entry in entries if entry.from_account is not None
    )
    return {
        "credited_microunits": credited_microunits,
        "debited_microunits": debited_microunits,
        "net_supply_microunits": credited_microunits - debited_microunits,
    }


def _account_balances(entries: list[LedgerEntry]) -> list[dict[str, Any]]:
    balances: dict[str, int] = {}
    for entry in entries:
        if entry.to_account is not None:
            balances[entry.to_account] = balances.get(entry.to_account, 0) + entry.amount_microunits
        if entry.from_account is not None:
            balances[entry.from_account] = (
                balances.get(entry.from_account, 0) - entry.amount_microunits
            )
    return [
        {"account": account, "balance_microunits": balances[account]}
        for account in sorted(balances)
    ]


def _normalized_accounts(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = [
        {
            "account": _validate_account(row["account"]),
            "balance_microunits": _validate_microunits(row["balance_microunits"]),
        }
        for row in accounts
    ]
    return sorted(normalized, key=lambda row: row["account"])


def _normalized_ledger_anchor(ledger_anchor: dict[str, Any]) -> dict[str, Any]:
    latest_sequence = ledger_anchor["latest_sequence"]
    latest_entry_hash = ledger_anchor["latest_entry_hash"]
    if not isinstance(latest_sequence, int) or latest_sequence < 0:
        raise ValueError("latest_sequence must be a non-negative integer")
    if latest_entry_hash is not None:
        latest_entry_hash = _validate_hash(latest_entry_hash)
    return {"latest_sequence": latest_sequence, "latest_entry_hash": latest_entry_hash}


def _account_tree_root(accounts: list[dict[str, Any]]) -> str:
    levels = _account_tree_levels(accounts)
    return levels[-1][0] if levels else _empty_accounts_hash()


def _account_tree_levels(accounts: list[dict[str, Any]]) -> list[list[str]]:
    normalized = _normalized_accounts(accounts)
    if not normalized:
        return []
    levels = [[_leaf_hash(row["account"], row["balance_microunits"]) for row in normalized]]
    while len(levels[-1]) > 1:
        previous = levels[-1]
        next_level: list[str] = []
        for index in range(0, len(previous), 2):
            left = previous[index]
            if index + 1 >= len(previous):
                next_level.append(left)
            else:
                next_level.append(_node_hash(left, previous[index + 1]))
        levels.append(next_level)
    return levels


def _leaf_hash(account: str, balance_microunits: int) -> str:
    return _tagged_hash(
        "mergework.ledger_snapshot.account_leaf.v1",
        {
            "account": _validate_account(account),
            "balance_microunits": _validate_microunits(balance_microunits),
        },
    )


def _node_hash(left_hash: str, right_hash: str) -> str:
    return _tagged_hash(
        "mergework.ledger_snapshot.account_node.v1",
        {"left": _validate_hash(left_hash), "right": _validate_hash(right_hash)},
    )


def _root_hash(
    *,
    accounts_root_hash: str,
    leaf_count: int,
    ledger_anchor: dict[str, Any],
) -> str:
    if not isinstance(leaf_count, int) or leaf_count < 0:
        raise ValueError("leaf_count must be a non-negative integer")
    return _tagged_hash(
        "mergework.ledger_snapshot.account_root.v1",
        {
            "accounts_root_hash": _validate_hash(accounts_root_hash),
            "leaf_count": leaf_count,
            "ledger_anchor": _normalized_ledger_anchor(ledger_anchor),
        },
    )


def _empty_accounts_hash() -> str:
    return _tagged_hash(
        "mergework.ledger_snapshot.empty_accounts.v1",
        {"leaf_count": 0},
    )


def _tagged_hash(tag: str, payload: dict[str, Any]) -> str:
    return sha256(f"{tag}\0{canonical_json(payload)}".encode()).hexdigest()


def _validate_account(account: str) -> str:
    if not isinstance(account, str) or not account:
        raise ValueError("account must be a non-empty string")
    return account


def _validate_microunits(value: int) -> int:
    if not isinstance(value, int):
        raise ValueError("balance_microunits must be an integer")
    return value


def _validate_hash(value: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError("hash must be 64 lowercase hex characters")
    if any(char not in "0123456789abcdef" for char in value):
        raise ValueError("hash must be 64 lowercase hex characters")
    return value


def _utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
