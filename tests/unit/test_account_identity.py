"""Which stored account a bank account lands on, across consents.

EnableBanking issues new account UIDs with every authorization, so re-linking
a bank must not turn an account without an IBAN into a second one.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from leggen.repositories import (
    AccountRepository,
    SessionRepository,
    TransactionFilter,
    TransactionRepository,
)
from leggen.repositories.db import get_db_connection
from leggen.services.sync_service import SyncService
from tests.helpers import bank_transaction, enablebanking_returns, seed_session

PAST = "2025-01-01T00:00:00+00:00"


def _card(uid: str, identification_hash: str | None = "hash-card") -> dict[str, Any]:
    """A card as EnableBanking returns it: masked number, no IBAN."""
    return {
        "uid": uid,
        "account_id": {"iban": None, "other": {"identification": "1234**5678"}},
        "identification_hash": identification_hash,
        "name": "Card",
        "currency": "EUR",
    }


def _current(uid: str) -> dict[str, Any]:
    return {
        "uid": uid,
        "account_id": {"iban": "IBAN1"},
        "identification_hash": "hash-iban",
        "name": "Current",
        "currency": "EUR",
    }


def _link(*accounts: Any, session_id: str, created_at: str = PAST) -> None:
    """Authorize the bank, replacing any earlier consent."""
    repo = SessionRepository()
    for session in repo.get_sessions():
        repo.delete_session(session["session_id"])
    seed_session(list(accounts), session_id=session_id, created_at=created_at)


async def _sync(
    *accounts: dict[str, Any], account_ids: list[str] | None = None
) -> list[str]:
    """Sync, with the bank serving `accounts`; returns the UIDs looked up."""
    service = SyncService()
    with enablebanking_returns(
        service,
        details={a["uid"]: a for a in accounts},
        transactions=[bank_transaction("tx-1", "COFFEE", "3.00")],
    ) as details:
        result = await service.sync_all_accounts(account_ids=account_ids)
    assert result.errors == []
    return [call.args[0] for call in details.call_args_list]


def _statuses() -> dict[str, str]:
    return {a["id"]: a["status"] for a in AccountRepository().get_accounts()}


def _transaction_count() -> int:
    return TransactionRepository().get_count(TransactionFilter())


def _later() -> str:
    return (datetime.now(UTC) + timedelta(minutes=1)).isoformat()


@pytest.mark.unit
class TestRelinkedAccounts:
    async def test_card_keeps_its_row_name_and_history(self, mock_db_path):
        _link(_card("uid-1"), session_id="first")
        await _sync(_card("uid-1"))
        repo = AccountRepository()
        repo.persist({**repo.get_account("uid-1"), "display_name": "My card"})

        _link(_card("uid-2"), session_id="second")
        await _sync(_card("uid-2"))

        assert _statuses() == {"uid-1": "READY"}
        assert repo.get_account("uid-1")["display_name"] == "My card"
        assert _transaction_count() == 1

    async def test_relinked_card_can_be_synced_by_its_stored_id(self, mock_db_path):
        _link(_card("uid-1"), session_id="first")
        await _sync(_card("uid-1"))
        _link(_card("uid-2"), session_id="second")

        looked_up = await _sync(_card("uid-2"), account_ids=["uid-1"])

        assert looked_up == ["uid-2"]
        assert _statuses() == {"uid-1": "READY"}

    async def test_card_from_a_bare_uid_session_is_recognised(self, mock_db_path):
        """Older sessions list UIDs only; the details carry the hash."""
        _link("uid-1", session_id="first")
        await _sync(_card("uid-1"))
        _link("uid-2", session_id="second")
        await _sync(_card("uid-2"))

        assert _statuses() == {"uid-1": "READY"}

    async def test_different_cards_stay_apart(self, mock_db_path):
        cards = [_card("uid-1", "hash-a"), _card("uid-2", "hash-b")]
        _link(*cards, session_id="first")
        await _sync(*cards)

        assert _statuses() == {"uid-1": "READY", "uid-2": "READY"}

    async def test_accounts_sharing_a_hash_are_never_merged(self, mock_db_path):
        """The hash derives from the account number, which e.g. the currency
        pockets of one account may share."""
        pockets = [_card("uid-1", "hash-same"), _card("uid-2", "hash-same")]
        _link(*pockets, session_id="first")
        await _sync(*pockets)
        await _sync(*pockets)

        assert _statuses() == {"uid-1": "READY", "uid-2": "READY"}

    async def test_accounts_without_a_hash_fall_back_to_the_uid(self, mock_db_path):
        cards = [_card("uid-1", None), _card("uid-2", None)]
        _link(*cards, session_id="first")
        await _sync(*cards)

        assert _statuses() == {"uid-1": "READY", "uid-2": "READY"}


@pytest.mark.unit
class TestDeletedAccounts:
    async def test_relinked_card_stays_deleted(self, mock_db_path):
        """Its row is named after a UID the current session no longer has."""
        _link(_card("uid-1"), session_id="first")
        await _sync(_card("uid-1"))
        _link(_card("uid-2"), session_id="second")
        await _sync(_card("uid-2"))
        AccountRepository().delete_account("uid-1")

        looked_up = await _sync(_card("uid-2"))

        assert looked_up == []
        assert _statuses() == {"uid-1": "DELETED"}
        assert _transaction_count() == 0

    async def test_account_with_an_iban_stays_deleted(self, mock_db_path):
        _link(_current("uid-1"), session_id="first")
        await _sync(_current("uid-1"))
        AccountRepository().delete_account("IBAN1")

        assert await _sync(_current("uid-1")) == []
        assert _statuses() == {"IBAN1": "DELETED"}

    async def test_bare_uid_session_keeps_the_account_deleted(self, mock_db_path):
        """The session does not reveal the IBAN, so the details have to."""
        _link("uid-1", session_id="first")
        await _sync(_current("uid-1"))
        AccountRepository().delete_account("IBAN1")

        await _sync(_current("uid-1"))

        assert _statuses() == {"IBAN1": "DELETED"}
        assert _transaction_count() == 0

    @pytest.mark.parametrize(
        ("account", "stored_id"), [(_card, "uid-1"), (_current, "IBAN1")]
    )
    async def test_authorizing_again_brings_the_account_back(
        self, mock_db_path, account, stored_id
    ):
        _link(account("uid-1"), session_id="first")
        await _sync(account("uid-1"))
        AccountRepository().delete_account(stored_id)

        _link(account("uid-2"), session_id="second", created_at=_later())
        await _sync(account("uid-2"))

        assert _statuses() == {stored_id: "READY"}
        assert AccountRepository().get_account(stored_id)["deleted_at"] is None

    async def test_deletion_without_a_recorded_time_holds_for_the_same_uid(
        self, mock_db_path
    ):
        """Accounts deleted before deleted_at existed."""
        _link(_card("uid-1"), session_id="first")
        await _sync(_card("uid-1"))
        AccountRepository().delete_account("uid-1")
        with get_db_connection() as conn:
            conn.execute("UPDATE accounts SET deleted_at = NULL")
            conn.commit()

        assert await _sync(_card("uid-1")) == []
        assert _statuses() == {"uid-1": "DELETED"}

    async def test_renaming_a_deleted_account_keeps_it_deleted(
        self, mock_db_path, api_client
    ):
        _link(_card("uid-1"), session_id="first")
        await _sync(_card("uid-1"))
        repo = AccountRepository()
        repo.delete_account("uid-1")
        before = repo.get_account("uid-1")

        response = api_client.put(
            "/api/v1/accounts/uid-1", json={"display_name": "Old card"}
        )

        assert response.status_code == 204
        assert repo.get_account("uid-1") == {**before, "display_name": "Old card"}
