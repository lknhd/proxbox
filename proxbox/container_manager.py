import asyncio
import logging

from .config import ProxmoxConfig
from .db import Database
from .models import Container, User, SIZES
from .proxmox_client import ProxmoxClient

logger = logging.getLogger(__name__)


class ContainerManager:
    def __init__(self, db: Database, proxmox: ProxmoxClient, config: ProxmoxConfig):
        self._db = db
        self._proxmox = proxmox
        self._config = config

    async def _run(self, func, *args):
        return await asyncio.to_thread(func, *args)

    async def create(
        self, user: User, name: str, size_name: str = "small"
    ) -> Container:
        if size_name not in SIZES:
            raise ValueError(f"Invalid size '{size_name}'. Choose: {', '.join(SIZES)}")

        existing = await self._db.get_container(user.id, name)
        if existing:
            raise ValueError(f"Container '{name}' already exists")

        vmid = await self._db.next_available_vmid(
            self._config.vmid_start, self._config.vmid_end
        )
        if vmid is None:
            raise RuntimeError("No available VMIDs in the configured range")

        size = SIZES[size_name]
        hostname = f"proxbox-{user.username}-{name}"

        ssh_keys = user.public_key
        if hasattr(self, '_gateway_public_key') and self._gateway_public_key:
            ssh_keys = f"{user.public_key}\n{self._gateway_public_key}"

        await self._run(
            self._proxmox.create_container, vmid, hostname, size, ssh_keys
        )

        container = await self._db.create_container(user.id, name, vmid, size_name)
        return container

    def set_gateway_public_key(self, key: str) -> None:
        self._gateway_public_key = key

    async def start(self, user: User, name: str) -> Container:
        container = await self._get_container(user, name)

        if container.status == "running":
            raise ValueError(f"Container '{name}' is already running")

        await self._run(self._proxmox.start_container, container.vmid)

        ip = await self._run(self._proxmox.wait_for_ip, container.vmid)
        await self._db.update_container(
            container.id, status="running", ip_address=ip
        )
        container.status = "running"
        container.ip_address = ip
        return container

    async def stop(self, user: User, name: str) -> Container:
        container = await self._get_container(user, name)

        if container.status == "stopped":
            raise ValueError(f"Container '{name}' is already stopped")

        await self._run(self._proxmox.stop_container, container.vmid)
        await self._db.update_container(
            container.id, status="stopped", ip_address=None
        )
        container.status = "stopped"
        container.ip_address = None
        return container

    async def pause(self, user: User, name: str) -> Container:
        container = await self._get_container(user, name)

        if container.status != "running":
            return container

        logger.info(f"Pausing container '{name}' (VMID {container.vmid})")
        # Delete existing snapshot if present before creating a new one
        if container.has_snapshot:
            await self._run(self._proxmox.delete_snapshot, container.vmid)
        await self._run(self._proxmox.create_snapshot, container.vmid)
        await self._run(self._proxmox.stop_container, container.vmid)
        await self._db.update_container(
            container.id, status="paused", ip_address=None, has_snapshot=True
        )
        container.status = "paused"
        container.ip_address = None
        container.has_snapshot = True
        return container

    async def resume(self, user: User, name: str) -> Container:
        container = await self._get_container(user, name)

        if container.status != "paused":
            raise ValueError(f"Container '{name}' is not paused")

        logger.info(f"Resuming container '{name}' (VMID {container.vmid})")
        if container.has_snapshot:
            await self._run(self._proxmox.rollback_snapshot, container.vmid)
            await self._run(self._proxmox.delete_snapshot, container.vmid)

        await self._run(self._proxmox.start_container, container.vmid)
        ip = await self._run(self._proxmox.wait_for_ip, container.vmid)

        await self._db.update_container(
            container.id, status="running", ip_address=ip, has_snapshot=False
        )
        container.status = "running"
        container.ip_address = ip
        container.has_snapshot = False
        return container

    async def destroy(self, user: User, name: str) -> None:
        container = await self._get_container(user, name)

        if container.status == "running":
            await self._run(self._proxmox.stop_container, container.vmid)

        if container.has_snapshot:
            await self._run(self._proxmox.delete_snapshot, container.vmid)

        await self._run(self._proxmox.destroy_container, container.vmid)
        await self._db.delete_container(container.id)

    async def list_containers(self, user: User) -> list[Container]:
        return await self._db.get_containers_for_user(user.id)

    async def get(self, user: User, name: str) -> Container | None:
        return await self._db.get_container(user.id, name)

    async def _get_container(self, user: User, name: str) -> Container:
        container = await self._db.get_container(user.id, name)
        if not container:
            raise ValueError(f"Container '{name}' not found")
        return container
