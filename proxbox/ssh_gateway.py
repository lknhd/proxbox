import asyncio
import logging

import asyncssh

from .command_handler import CommandHandler
from .config import GatewayConfig
from .container_manager import ContainerManager
from .models import User
from .ssh_proxy import SSHProxy
from .user_manager import UserManager

logger = logging.getLogger(__name__)

# Map connections to authenticated users
_connection_users: dict[asyncssh.SSHServerConnection, User] = {}


class ProxboxSSHServer(asyncssh.SSHServer):
    def __init__(self, user_manager: UserManager):
        self._user_manager = user_manager
        self._conn: asyncssh.SSHServerConnection | None = None

    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self._conn = conn
        peer = conn.get_extra_info("peername")
        logger.info(f"SSH connection from {peer[0]}:{peer[1]}")

    def connection_lost(self, exc: Exception | None) -> None:
        if self._conn and self._conn in _connection_users:
            del _connection_users[self._conn]
        if exc:
            logger.warning(f"Connection lost: {exc}")

    def begin_auth(self, username: str) -> bool:
        return True  # Require auth

    def public_key_auth_supported(self) -> bool:
        return True

    async def validate_public_key(
        self, username: str, key: asyncssh.SSHKey
    ) -> bool:
        user = await self._user_manager.identify(username, key)
        if self._conn:
            _connection_users[self._conn] = user
        logger.info(f"Authenticated user {user.fingerprint[:20]}...")
        return True

    def password_auth_supported(self) -> bool:
        return False


async def start_gateway(
    config: GatewayConfig,
    container_manager: ContainerManager,
    user_manager: UserManager,
    ssh_proxy: SSHProxy,
) -> asyncssh.SSHAcceptor:
    command_handler = CommandHandler(container_manager, ssh_proxy)

    async def process_factory(process: asyncssh.SSHServerProcess) -> None:
        conn = process.channel.get_connection()
        user = _connection_users.get(conn)
        if not user:
            process.stderr.write("Error: Authentication required.\n")
            process.exit(1)
            return

        await command_handler.handle(process, user)

    server = await asyncssh.create_server(
        lambda: ProxboxSSHServer(user_manager),
        host=config.host or "",
        port=config.port,
        server_host_keys=[config.host_key_path],
        process_factory=process_factory,
    )

    logger.info(f"Proxbox gateway listening on port {config.port}")
    return server
