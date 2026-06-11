from __future__ import annotations

import json
from datetime import UTC, datetime

from app.db import create_schema, session_scope
from app.ledger.service import (
    GENESIS_SUPPLY_MICRO,
    TREASURY_ACCOUNT,
    add_ledger_entry,
    create_bounty,
    ensure_genesis,
    pay_bounty,
)
from app.ledger.snapshot import (
    LEDGER_SNAPSHOT_ACCOUNT_MERKLE_SCHEMA,
    LEDGER_SNAPSHOT_ACCOUNT_PROOF_SCHEMA,
    LEDGER_SNAPSHOT_MERKLE_ALGORITHM,
    LEDGER_SNAPSHOT_SCHEMA,
    LEDGER_SNAPSHOT_SCHEMA_VERSION,
    account_balance_proof,
    account_merkle_summary,
    ledger_snapshot,
    ledger_snapshot_json,
    ledger_snapshot_schema_json,
    verify_account_balance_proof,
)
from app.models import LedgerEntry
from scripts.export_ledger_snapshot import main as export_ledger_snapshot_main
from scripts.export_ledger_snapshot import read_only_session_scope


def test_ledger_snapshot_exports_deterministic_integer_balances(sqlite_url: str) -> None:
    create_schema(sqlite_url)
    generated_at = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        bounty = create_bounty(
            session,
            repo="ramimbo/mergework",
            issue_number=764,
            issue_url="https://github.com/ramimbo/mergework/issues/764",
            title="Snapshot exporter",
            reward_mrwk="12.5",
            max_awards=2,
            acceptance="Focused read-only ledger snapshot exporter.",
        )
        pay_bounty(
            session,
            bounty_id=bounty.id,
            to_account="github:alice",
            submission_url="https://github.com/ramimbo/mergework/pull/800",
            accepted_by="maintainer",
            verifier_result={"label": "mrwk:accepted"},
        )

        first = ledger_snapshot(
            session,
            generated_at=generated_at,
            source_mode="test",
            source_host="https://mrwk.example",
        )
        second = ledger_snapshot(
            session,
            generated_at=generated_at,
            source_mode="test",
            source_host="https://mrwk.example",
        )

    first_json = ledger_snapshot_json(first)
    second_json = ledger_snapshot_json(second)

    assert first == second
    assert first_json == second_json
    assert first_json.endswith("\n")
    assert json.loads(first_json) == first
    assert first["schema"] == LEDGER_SNAPSHOT_SCHEMA
    assert first["schema_version"] == LEDGER_SNAPSHOT_SCHEMA_VERSION
    assert first["generated_at"] == "2026-06-02T12:00:00.000000Z"
    assert first["source"] == {"mode": "test", "host": "https://mrwk.example"}
    assert first["proposal_validation"]["status"] == "partial"
    assert first["genesis_supply_microunits"] == GENESIS_SUPPLY_MICRO
    assert first["ledger_anchor"]["latest_sequence"] == 3
    assert isinstance(first["ledger_anchor"]["latest_entry_hash"], str)
    assert first["account_merkle"] == account_merkle_summary(
        first["accounts"], first["ledger_anchor"]
    )
    assert first["account_merkle"]["schema"] == LEDGER_SNAPSHOT_ACCOUNT_MERKLE_SCHEMA
    assert first["account_merkle"]["algorithm"] == LEDGER_SNAPSHOT_MERKLE_ALGORITHM
    assert first["account_merkle"]["leaf_count"] == 3
    assert first["account_merkle"]["ledger_anchor"] == first["ledger_anchor"]
    assert first["verification"] == {
        "hash_chain_ok": True,
        "supply_conservation_ok": True,
    }
    assert first["totals"] == {
        "credited_microunits": GENESIS_SUPPLY_MICRO + 25_000_000 + 12_500_000,
        "debited_microunits": 25_000_000 + 12_500_000,
        "net_supply_microunits": GENESIS_SUPPLY_MICRO,
    }
    assert first["accounts"] == [
        {"account": "github:alice", "balance_microunits": 12_500_000},
        {"account": "reserve:bounty:1", "balance_microunits": 12_500_000},
        {
            "account": TREASURY_ACCOUNT,
            "balance_microunits": GENESIS_SUPPLY_MICRO - 25_000_000,
        },
    ]
    assert all(isinstance(row["balance_microunits"], int) for row in first["accounts"])


def test_ledger_snapshot_reports_hash_chain_failure(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        entry = session.get(LedgerEntry, 1)
        assert entry is not None
        entry.reference = "tampered-genesis"

        snapshot = ledger_snapshot(session, generated_at=datetime(2026, 6, 2, tzinfo=UTC))

    assert snapshot["verification"]["hash_chain_ok"] is False
    assert snapshot["verification"]["supply_conservation_ok"] is True


def test_ledger_snapshot_reports_supply_conservation_failure(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        add_ledger_entry(
            session,
            entry_type="test_airdrop",
            from_account=None,
            to_account="github:alice",
            amount_microunits=1,
            reference="test-airdrop",
        )

        snapshot = ledger_snapshot(session, generated_at=datetime(2026, 6, 2, tzinfo=UTC))

    assert snapshot["verification"]["hash_chain_ok"] is True
    assert snapshot["verification"]["supply_conservation_ok"] is False
    assert snapshot["totals"]["net_supply_microunits"] == GENESIS_SUPPLY_MICRO + 1


def test_ledger_snapshot_handles_empty_ledger(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        snapshot = ledger_snapshot(session, generated_at=datetime(2026, 6, 2, tzinfo=UTC))

    assert snapshot["ledger_anchor"] == {"latest_sequence": 0, "latest_entry_hash": None}
    assert snapshot["accounts"] == []
    assert snapshot["account_merkle"]["leaf_count"] == 0
    assert snapshot["account_merkle"]["ledger_anchor"] == snapshot["ledger_anchor"]
    assert isinstance(snapshot["account_merkle"]["accounts_root_hash"], str)
    assert isinstance(snapshot["account_merkle"]["root_hash"], str)
    assert snapshot["totals"] == {
        "credited_microunits": 0,
        "debited_microunits": 0,
        "net_supply_microunits": 0,
    }
    assert snapshot["verification"] == {
        "hash_chain_ok": True,
        "supply_conservation_ok": False,
    }


def test_exporter_read_only_session_rolls_back_writes(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with read_only_session_scope(sqlite_url) as session:
        ensure_genesis(session)

    with session_scope(sqlite_url) as session:
        assert session.get(LedgerEntry, 1) is None


def test_exporter_main_accepts_schema_argv(capsys) -> None:
    assert export_ledger_snapshot_main(["--schema"]) == 0

    schema = json.loads(capsys.readouterr().out)

    assert schema["$id"] == LEDGER_SNAPSHOT_SCHEMA


def test_exporter_main_accepts_snapshot_argv(sqlite_url: str, capsys) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)

    assert (
        export_ledger_snapshot_main(
            [
                "--database-url",
                sqlite_url,
                "--source-host",
                "https://mrwk.example",
                "--source-mode",
                "test",
            ]
        )
        == 0
    )

    snapshot = json.loads(capsys.readouterr().out)

    assert snapshot["source"] == {"mode": "test", "host": "https://mrwk.example"}
    assert snapshot["ledger_anchor"]["latest_sequence"] == 1
    assert snapshot["verification"]["hash_chain_ok"] is True


def test_ledger_snapshot_schema_is_deterministic_json() -> None:
    schema = json.loads(ledger_snapshot_schema_json())

    assert schema["$id"] == LEDGER_SNAPSHOT_SCHEMA
    assert schema["properties"]["account_merkle"]["properties"]["algorithm"] == {
        "const": LEDGER_SNAPSHOT_MERKLE_ALGORITHM
    }
    assert schema["properties"]["accounts"]["items"]["properties"]["balance_microunits"] == {
        "type": "integer"
    }
    assert ledger_snapshot_schema_json() == ledger_snapshot_schema_json()


def test_account_balance_proof_verifies_single_account_snapshot(sqlite_url: str) -> None:
    create_schema(sqlite_url)
    generated_at = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)

        snapshot = ledger_snapshot(session, generated_at=generated_at)
        proof = account_balance_proof(snapshot, TREASURY_ACCOUNT)

    assert proof["schema"] == LEDGER_SNAPSHOT_ACCOUNT_PROOF_SCHEMA
    assert proof["algorithm"] == LEDGER_SNAPSHOT_MERKLE_ALGORITHM
    assert proof["account"] == TREASURY_ACCOUNT
    assert proof["balance_microunits"] == GENESIS_SUPPLY_MICRO
    assert proof["leaf_index"] == 0
    assert proof["leaf_count"] == 1
    assert proof["siblings"] == []
    assert proof["accounts_root_hash"] == snapshot["account_merkle"]["accounts_root_hash"]
    assert proof["root_hash"] == snapshot["account_merkle"]["root_hash"]
    assert verify_account_balance_proof(proof) is True


def test_account_balance_proof_is_sorted_and_deterministic(sqlite_url: str) -> None:
    create_schema(sqlite_url)
    first_time = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
    second_time = datetime(2026, 6, 3, 12, 0, tzinfo=UTC)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        add_ledger_entry(
            session,
            entry_type="test_credit",
            from_account=TREASURY_ACCOUNT,
            to_account="github:zara",
            amount_microunits=2_000_000,
            reference="test-zara",
        )
        add_ledger_entry(
            session,
            entry_type="test_credit",
            from_account=TREASURY_ACCOUNT,
            to_account="github:alice",
            amount_microunits=1_000_000,
            reference="test-alice",
        )

        first = ledger_snapshot(
            session,
            generated_at=first_time,
            source_mode="test-a",
            source_host="https://a.example",
        )
        second = ledger_snapshot(
            session,
            generated_at=second_time,
            source_mode="test-b",
            source_host="https://b.example",
        )
        proof = account_balance_proof(first, "github:alice")

    assert [row["account"] for row in first["accounts"]] == [
        "github:alice",
        "github:zara",
        TREASURY_ACCOUNT,
    ]
    assert first["generated_at"] != second["generated_at"]
    assert first["source"] != second["source"]
    assert first["account_merkle"] == second["account_merkle"]
    assert proof["leaf_index"] == 0
    assert len(proof["siblings"]) == 2
    assert proof["root_hash"] == first["account_merkle"]["root_hash"]
    assert verify_account_balance_proof(proof) is True


def test_account_balance_proof_rejects_tampering(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        add_ledger_entry(
            session,
            entry_type="test_credit",
            from_account=TREASURY_ACCOUNT,
            to_account="github:alice",
            amount_microunits=1_000_000,
            reference="test-alice",
        )
        snapshot = ledger_snapshot(session, generated_at=datetime(2026, 6, 2, tzinfo=UTC))
        proof = account_balance_proof(snapshot, "github:alice")

    balance_tampered = dict(proof, balance_microunits=proof["balance_microunits"] + 1)
    account_tampered = dict(proof, account="github:bob")
    anchor_tampered = dict(
        proof,
        ledger_anchor={
            **proof["ledger_anchor"],
            "latest_sequence": proof["ledger_anchor"]["latest_sequence"] + 1,
        },
    )
    sibling_tampered = dict(
        proof,
        siblings=[
            {**proof["siblings"][0], "hash": "0" * 64},
            *proof["siblings"][1:],
        ],
    )

    assert verify_account_balance_proof(proof) is True
    assert verify_account_balance_proof(balance_tampered) is False
    assert verify_account_balance_proof(account_tampered) is False
    assert verify_account_balance_proof(anchor_tampered) is False
    assert verify_account_balance_proof(sibling_tampered) is False


def test_account_balance_proof_requires_present_account(sqlite_url: str) -> None:
    create_schema(sqlite_url)

    with session_scope(sqlite_url) as session:
        ensure_genesis(session)
        snapshot = ledger_snapshot(session, generated_at=datetime(2026, 6, 2, tzinfo=UTC))

    try:
        account_balance_proof(snapshot, "github:missing")
    except ValueError as exc:
        assert str(exc) == "account is not present in snapshot"
    else:
        raise AssertionError("missing account should not produce a proof")
