import aiosqlite
from datetime import datetime

from .models import Container, User

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL DEFAULT '',
    fingerprint TEXT UNIQUE NOT NULL,
    public_key TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS containers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    vmid INTEGER UNIQUE NOT NULL,
    size TEXT NOT NULL DEFAULT 'small',
    status TEXT NOT NULL DEFAULT 'stopped',
    ip_address TEXT,
    has_snapshot INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, name)
);
"""


class Database:
    def __init__(self, db_path: str):
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    def _row_to_user(self, row: aiosqlite.Row) -> User:
        return User(
            id=row["id"],
            username=row["username"],
            fingerprint=row["fingerprint"],
            public_key=row["public_key"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def _row_to_container(self, row: aiosqlite.Row) -> Container:
        return Container(
            id=row["id"],
            user_id=row["user_id"],
            name=row["name"],
            vmid=row["vmid"],
            size=row["size"],
            status=row["status"],
            ip_address=row["ip_address"],
            has_snapshot=bool(row["has_snapshot"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    async def get_or_create_user(
        self, username: str, fingerprint: str, public_key: str
    ) -> User:
        async with self._db.execute(
            "SELECT * FROM users WHERE fingerprint = ?", (fingerprint,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                # Update username if it changed
                if row["username"] != username:
                    await self._db.execute(
                        "UPDATE users SET username = ? WHERE id = ?",
                        (username, row["id"]),
                    )
                    await self._db.commit()
                    async with self._db.execute(
                        "SELECT * FROM users WHERE id = ?", (row["id"],)
                    ) as c:
                        return self._row_to_user(await c.fetchone())
                return self._row_to_user(row)

        async with self._db.execute(
            "INSERT INTO users (username, fingerprint, public_key) VALUES (?, ?, ?)",
            (username, fingerprint, public_key),
        ) as cursor:
            user_id = cursor.lastrowid
        await self._db.commit()

        async with self._db.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return self._row_to_user(row)

    async def create_container(
        self, user_id: int, name: str, vmid: int, size: str
    ) -> Container:
        async with self._db.execute(
            "INSERT INTO containers (user_id, name, vmid, size) VALUES (?, ?, ?, ?)",
            (user_id, name, vmid, size),
        ) as cursor:
            container_id = cursor.lastrowid
        await self._db.commit()

        async with self._db.execute(
            "SELECT * FROM containers WHERE id = ?", (container_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return self._row_to_container(row)

    async def get_containers_for_user(self, user_id: int) -> list[Container]:
        async with self._db.execute(
            "SELECT * FROM containers WHERE user_id = ? ORDER BY name", (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [self._row_to_container(r) for r in rows]

    async def get_container(self, user_id: int, name: str) -> Container | None:
        async with self._db.execute(
            "SELECT * FROM containers WHERE user_id = ? AND name = ?",
            (user_id, name),
        ) as cursor:
            row = await cursor.fetchone()
            return self._row_to_container(row) if row else None

    async def update_container(
        self,
        container_id: int,
        *,
        status: str | None = None,
        ip_address: str | None = ...,
        has_snapshot: bool | None = None,
    ) -> None:
        updates = []
        params = []
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if ip_address is not ...:
            updates.append("ip_address = ?")
            params.append(ip_address)
        if has_snapshot is not None:
            updates.append("has_snapshot = ?")
            params.append(int(has_snapshot))

        if not updates:
            return

        params.append(container_id)
        await self._db.execute(
            f"UPDATE containers SET {', '.join(updates)} WHERE id = ?", params
        )
        await self._db.commit()

    async def delete_container(self, container_id: int) -> None:
        await self._db.execute("DELETE FROM containers WHERE id = ?", (container_id,))
        await self._db.commit()

    async def next_available_vmid(self, vmid_start: int, vmid_end: int) -> int | None:
        async with self._db.execute(
            "SELECT vmid FROM containers ORDER BY vmid"
        ) as cursor:
            used = {row["vmid"] for row in await cursor.fetchall()}

        for vmid in range(vmid_start, vmid_end + 1):
            if vmid not in used:
                return vmid
        return None
