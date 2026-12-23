from datetime import UTC, datetime
from typing import Any

from leggen.repositories.db import get_db_connection


class AccountRepository:
    """Repository for account data operations"""

    def persist(self, account_data: dict[str, Any]) -> dict[str, Any]:
        """Persist account details to database"""
        with get_db_connection() as conn:
            cursor = conn.cursor()

            # Check if account exists and preserve what the bank doesn't send
            cursor.execute(
                "SELECT display_name, logo, identification_hash FROM accounts WHERE id = ?",
                (account_data["id"],),
            )
            existing_row = cursor.fetchone()
            existing_display_name = existing_row[0] if existing_row else None
            existing_logo = existing_row[1] if existing_row else None
            existing_hash = existing_row[2] if existing_row else None

            # Use existing values if not provided in account_data
            display_name = account_data.get("display_name", existing_display_name)
            logo = account_data.get("logo") or existing_logo
            identification_hash = (
                account_data.get("identification_hash") or existing_hash
            )

            cursor.execute(
                """INSERT OR REPLACE INTO accounts (
                id,
                institution_id,
                status,
                iban,
                name,
                currency,
                created,
                last_accessed,
                last_updated,
                display_name,
                logo,
                identification_hash,
                deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account_data["id"],
                    account_data["institution_id"],
                    account_data["status"],
                    account_data.get("iban"),
                    account_data.get("name"),
                    account_data.get("currency"),
                    account_data["created"],
                    account_data.get("last_accessed"),
                    account_data.get("last_updated", account_data["created"]),
                    display_name,
                    logo,
                    identification_hash,
                    account_data.get("deleted_at"),
                ),
            )
            conn.commit()

        return account_data

    def get_accounts(
        self,
        account_ids: list[str] | None = None,
        include_deleted: bool = True,
    ) -> list[dict[str, Any]]:
        """Get account details from database"""
        with get_db_connection(row_factory=True) as conn:
            cursor = conn.cursor()

            query = "SELECT * FROM accounts"
            params: list = []
            conditions = []

            if account_ids:
                placeholders = ",".join("?" * len(account_ids))
                conditions.append(f"id IN ({placeholders})")
                params.extend(account_ids)

            if not include_deleted:
                conditions.append("status != 'DELETED'")

            if conditions:
                query += " WHERE " + " AND ".join(conditions)

            query += " ORDER BY created DESC"

            cursor.execute(query, params)
            rows = cursor.fetchall()

            return [dict(row) for row in rows]

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        """Get specific account details from database"""
        with get_db_connection(row_factory=True) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT * FROM accounts WHERE id = ?", (account_id,))
            row = cursor.fetchone()

            if row:
                return dict(row)
            return None

    def find_by_identification_hash(
        self, identification_hash: str
    ) -> dict[str, Any] | None:
        """The account carrying this EnableBanking identification hash.

        An active account wins over a deleted one, then the most recent.
        """
        with get_db_connection(row_factory=True) as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE identification_hash = ?"
                " ORDER BY status = 'DELETED', created DESC LIMIT 1",
                (identification_hash,),
            ).fetchone()
            return dict(row) if row else None

    def delete_account(self, account_id: str, delete_data: bool = True) -> bool:
        """Soft-delete an account and optionally delete its associated data.

        Sets the account status to 'DELETED' instead of removing the row,
        so account metadata remains available for display purposes.

        Returns True if the account existed and was soft-deleted.
        """
        with get_db_connection() as conn:
            cursor = conn.cursor()

            # Check if account exists
            cursor.execute("SELECT id FROM accounts WHERE id = ?", (account_id,))
            if not cursor.fetchone():
                return False

            if delete_data:
                cursor.execute(
                    "DELETE FROM transactions WHERE accountId = ?", (account_id,)
                )
                cursor.execute(
                    "DELETE FROM balances WHERE account_id = ?", (account_id,)
                )

            cursor.execute(
                "UPDATE accounts SET status = 'DELETED', deleted_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), account_id),
            )
            conn.commit()
            return True
