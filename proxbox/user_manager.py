import asyncssh

from .db import Database
from .models import User


class UserManager:
    def __init__(self, db: Database):
        self._db = db

    async def identify(self, username: str, key: asyncssh.SSHKey) -> User:
        fingerprint = key.get_fingerprint()
        public_key = key.export_public_key("openssh").decode().strip()
        return await self._db.get_or_create_user(username, fingerprint, public_key)
