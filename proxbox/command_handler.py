import logging

import asyncssh

from .container_manager import ContainerManager
from .models import SIZES, User
from .ssh_proxy import SSHProxy

logger = logging.getLogger(__name__)

BANNER = r"""
 ____  ____   _____  ______   _____  __  __
|  _ \|  _ \ / _ \ \/ /  _ \ / _ \ \/ / \ \
| |_) | |_) | | | \  /| |_) | | | \  /   \ \
|  __/|  _ <| |_| /  \|  _ <| |_| /  \   / /
|_|   |_| \_\\___/_/\_\_| \_\\___/_/\_\ /_/

"""

HELP_TEXT = """COMMANDS:
  create <name> [size]    Create a new container (sizes: small, medium, large)
  list                    List your containers
  start <name>            Start a stopped container
  stop <name>             Stop a running container
  ssh <name>              Connect to a container (auto-starts/resumes)
  destroy <name>          Permanently delete a container
  help                    Show this help message

SIZES:
  small     1 vCPU,  1 GB RAM,  8 GB disk  (default)
  medium    2 vCPU,  4 GB RAM,  8 GB disk
  large     4 vCPU,  8 GB RAM,  8 GB disk

EXAMPLES:
  ssh proxbox create dev
  ssh proxbox create big-box large
  ssh proxbox ssh dev
  ssh proxbox list
  ssh proxbox destroy dev
"""


class CommandHandler:
    def __init__(
        self,
        container_manager: ContainerManager,
        ssh_proxy: SSHProxy,
    ):
        self._cm = container_manager
        self._proxy = ssh_proxy

    async def handle(self, process: asyncssh.SSHServerProcess, user: User) -> None:
        command = process.command

        if command is None:
            self._write(process, BANNER + HELP_TEXT)
            process.exit(0)
            return

        parts = command.strip().split()
        cmd = parts[0] if parts else "help"
        args = parts[1:]

        try:
            match cmd:
                case "help":
                    self._write(process, BANNER + HELP_TEXT)
                case "create":
                    await self._handle_create(process, user, args)
                case "list" | "ls":
                    await self._handle_list(process, user)
                case "start":
                    await self._handle_start(process, user, args)
                case "stop":
                    await self._handle_stop(process, user, args)
                case "ssh" | "connect":
                    await self._handle_ssh(process, user, args)
                case "destroy" | "rm":
                    await self._handle_destroy(process, user, args)
                case _:
                    self._error(process, f"Unknown command: {cmd}")
                    self._write(process, "Run 'help' to see available commands.\n")
                    process.exit(1)
                    return
        except ValueError as e:
            self._error(process, str(e))
            process.exit(1)
            return
        except Exception as e:
            logger.exception(f"Command error: {e}")
            self._error(process, f"Internal error: {e}")
            process.exit(1)
            return

        process.exit(0)

    async def _handle_create(
        self, process: asyncssh.SSHServerProcess, user: User, args: list[str]
    ) -> None:
        if not args:
            self._error(process, "Usage: create <name> [small|medium|large]")
            process.exit(1)
            return

        name = args[0]
        size = args[1] if len(args) > 1 else "small"

        self._write(process, f"Creating container '{name}' (size: {size})...\n")
        container = await self._cm.create(user, name, size)
        self._write(
            process,
            f"Container '{name}' created (VMID: {container.vmid})\n"
            f"Connect with: ssh proxbox ssh {name}\n",
        )

    async def _handle_list(
        self, process: asyncssh.SSHServerProcess, user: User
    ) -> None:
        containers = await self._cm.list_containers(user)

        if not containers:
            self._write(process, "No containers. Create one with: create <name>\n")
            return

        header = f"{'NAME':<16} {'SIZE':<8} {'STATUS':<10} {'IP ADDRESS':<16}\n"
        separator = f"{'─' * 15:<16} {'─' * 7:<8} {'─' * 9:<10} {'─' * 15:<16}\n"
        self._write(process, header + separator)

        for c in containers:
            ip = c.ip_address or "-"
            self._write(
                process, f"{c.name:<16} {c.size:<8} {c.status:<10} {ip:<16}\n"
            )

    async def _handle_start(
        self, process: asyncssh.SSHServerProcess, user: User, args: list[str]
    ) -> None:
        if not args:
            self._error(process, "Usage: start <name>")
            process.exit(1)
            return

        name = args[0]
        self._write(process, f"Starting '{name}'...\n")
        container = await self._cm.start(user, name)
        ip = container.ip_address or "pending"
        self._write(process, f"Container '{name}' started (IP: {ip})\n")

    async def _handle_stop(
        self, process: asyncssh.SSHServerProcess, user: User, args: list[str]
    ) -> None:
        if not args:
            self._error(process, "Usage: stop <name>")
            process.exit(1)
            return

        name = args[0]
        self._write(process, f"Stopping '{name}'...\n")
        await self._cm.stop(user, name)
        self._write(process, f"Container '{name}' stopped.\n")

    async def _handle_ssh(
        self, process: asyncssh.SSHServerProcess, user: User, args: list[str]
    ) -> None:
        if not args:
            self._error(process, "Usage: ssh <name>")
            process.exit(1)
            return

        name = args[0]
        container = await self._cm.get(user, name)
        if not container:
            self._error(process, f"Container '{name}' not found")
            process.exit(1)
            return

        # The proxy handles start/resume and the interactive session
        await self._proxy.connect(process, user, container)

    async def _handle_destroy(
        self, process: asyncssh.SSHServerProcess, user: User, args: list[str]
    ) -> None:
        if not args:
            self._error(process, "Usage: destroy <name>")
            process.exit(1)
            return

        name = args[0]
        self._write(process, f"Destroying '{name}'...\n")
        await self._cm.destroy(user, name)
        self._write(process, f"Container '{name}' destroyed.\n")

    def _write(self, process: asyncssh.SSHServerProcess, text: str) -> None:
        process.stdout.write(text)

    def _error(self, process: asyncssh.SSHServerProcess, text: str) -> None:
        process.stderr.write(f"Error: {text}\n")
