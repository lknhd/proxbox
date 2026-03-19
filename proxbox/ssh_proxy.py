import asyncio
import logging

import asyncssh

from .container_manager import ContainerManager
from .models import Container, User

logger = logging.getLogger(__name__)


class ContainerSession(asyncssh.SSHClientSession):
    """Handles data received from the container and forwards to the client."""

    def __init__(self, client_process):
        self._client_process = client_process
        self._chan = None

    def connection_made(self, chan):
        self._chan = chan

    def data_received(self, data, datatype):
        try:
            if datatype == asyncssh.EXTENDED_DATA_STDERR:
                self._client_process.stderr.write(data)
            else:
                self._client_process.stdout.write(data)
        except (OSError, asyncssh.ConnectionLost):
            pass

    def eof_received(self):
        return False

    def connection_lost(self, exc):
        try:
            self._client_process.exit(0)
        except (OSError, asyncssh.ConnectionLost):
            pass


class SSHProxy:
    def __init__(self, container_manager: ContainerManager, gateway_key_path: str):
        self._container_manager = container_manager
        self._gateway_key_path = gateway_key_path

    async def connect(
        self,
        process: asyncssh.SSHServerProcess,
        user: User,
        container: Container,
    ) -> None:
        # Auto-start or resume the container if needed
        if container.status == "paused":
            process.stdout.write("Resuming container...\r\n")
            container = await self._container_manager.resume(user, container.name)
        elif container.status == "stopped":
            process.stdout.write("Starting container...\r\n")
            container = await self._container_manager.start(user, container.name)

        if not container.ip_address:
            process.stderr.write("Error: Container has no IP address.\r\n")
            process.exit(1)
            return

        process.stdout.write(
            f"Connecting to {container.name} ({container.ip_address})...\r\n"
        )

        # Retry SSH connection — sshd may take a few seconds to start
        conn = None
        for attempt in range(10):
            try:
                conn = await asyncssh.connect(
                    container.ip_address,
                    port=22,
                    username="root",
                    known_hosts=None,
                    client_keys=[self._gateway_key_path],
                    login_timeout=15,
                )
                break
            except Exception as e:
                if attempt == 9:
                    process.stderr.write(
                        f"Failed to connect to container: {e}\r\n"
                    )
                    process.exit(1)
                    return
                await asyncio.sleep(2)

        if not conn:
            process.stderr.write("Failed to connect to container.\r\n")
            process.exit(1)
            return

        try:
            # Get terminal info from the client
            term_type = process.get_terminal_type() or "xterm-256color"
            term_size = process.get_terminal_size()
            width = term_size[0] if term_size else 80
            height = term_size[1] if term_size else 24

            # Open a session on the container — do NOT set encoding=None
            # so that data types match the gateway process (string mode)
            container_chan, container_session = await conn.create_session(
                lambda: ContainerSession(process),
                term_type=term_type,
                term_size=(width, height),
            )

            # Forward stdin from the client to the container
            async def forward_stdin():
                try:
                    async for data in process.stdin:
                        if data:
                            container_chan.write(data)
                except (asyncssh.BreakReceived, asyncssh.ConnectionLost,
                        OSError, EOFError):
                    pass
                finally:
                    try:
                        container_chan.write_eof()
                    except OSError:
                        pass

            stdin_task = asyncio.create_task(forward_stdin())

            # Wait for the container channel to close
            await container_chan.wait_closed()

            stdin_task.cancel()
            try:
                await stdin_task
            except asyncio.CancelledError:
                pass

        except Exception as e:
            logger.error(f"SSH proxy error: {e}")
        finally:
            conn.close()

            # Pause the container on disconnect
            try:
                await self._container_manager.pause(user, container.name)
                logger.info(f"Container '{container.name}' paused on disconnect")
            except Exception as e:
                logger.error(f"Failed to pause container '{container.name}': {e}")
