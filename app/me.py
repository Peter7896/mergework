from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.ledger.service import format_mrwk, get_balance, linked_wallet_for_github
from app.serializers import wallet_to_dict


def me_page_context(session: Session, login: str | None) -> dict[str, Any]:
    github_balance_mrwk = "0"
    linked_wallet_address = ""
    linked_wallet: dict[str, Any] | None = None
    if login:
        github_balance_mrwk = format_mrwk(get_balance(session, f"github:{login}"))
        wallet = linked_wallet_for_github(session, login)
        if wallet:
            linked_wallet_address = wallet.address
            linked_wallet = wallet_to_dict(session, wallet)
    return {
        "github_login": login,
        "github_balance_mrwk": github_balance_mrwk,
        "linked_wallet_address": linked_wallet_address,
        "linked_wallet": linked_wallet,
    }
