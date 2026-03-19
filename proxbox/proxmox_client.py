import logging
import time

from proxmoxer import ProxmoxAPI

from .config import ProxmoxConfig
from .models import ContainerSize

logger = logging.getLogger(__name__)

SNAPSHOT_NAME = "proxbox_pause"


class ProxmoxClient:
    def __init__(self, config: ProxmoxConfig):
        self._api = ProxmoxAPI(
            config.host,
            port=config.port,
            user=config.user,
            token_name=config.token_name,
            token_value=config.token_value,
            verify_ssl=config.verify_ssl,
        )
        self._node = config.node
        self._storage = config.storage
        self._template = config.template
        self._bridge = config.bridge

    @property
    def _lxc(self):
        return self._api.nodes(self._node).lxc

    def create_container(
        self,
        vmid: int,
        hostname: str,
        size: ContainerSize,
        ssh_public_keys: str,
    ) -> None:
        logger.info(f"Creating LXC {vmid} ({hostname}, {size.name})")
        upid = self._lxc.create(
            vmid=vmid,
            hostname=hostname,
            ostemplate=self._template,
            cores=size.cores,
            memory=size.memory_mb,
            swap=512,
            storage=self._storage,
            rootfs=f"{self._storage}:{size.disk_gb}",
            net0=f"name=eth0,bridge={self._bridge},ip=dhcp",
            start=0,
            unprivileged=1,
            **{"ssh-public-keys": ssh_public_keys},
        )
        self._wait_for_task(upid)
        logger.info(f"LXC {vmid} created")

    def start_container(self, vmid: int) -> None:
        logger.info(f"Starting LXC {vmid}")
        upid = self._lxc(vmid).status.start.post()
        self._wait_for_task(upid)
        logger.info(f"LXC {vmid} started")

    def stop_container(self, vmid: int) -> None:
        logger.info(f"Stopping LXC {vmid}")
        upid = self._lxc(vmid).status.stop.post()
        self._wait_for_task(upid)
        logger.info(f"LXC {vmid} stopped")

    def destroy_container(self, vmid: int) -> None:
        logger.info(f"Destroying LXC {vmid}")
        upid = self._lxc(vmid).delete(purge=1)
        self._wait_for_task(upid)
        logger.info(f"LXC {vmid} destroyed")

    def create_snapshot(self, vmid: int) -> None:
        logger.info(f"Creating snapshot for LXC {vmid}")
        upid = self._lxc(vmid).snapshot.create(
            snapname=SNAPSHOT_NAME, description="proxbox pause"
        )
        self._wait_for_task(upid)
        logger.info(f"Snapshot created for LXC {vmid}")

    def rollback_snapshot(self, vmid: int) -> None:
        logger.info(f"Rolling back snapshot for LXC {vmid}")
        upid = self._lxc(vmid).snapshot(SNAPSHOT_NAME).rollback.post()
        self._wait_for_task(upid)
        logger.info(f"Snapshot rolled back for LXC {vmid}")

    def delete_snapshot(self, vmid: int) -> None:
        logger.info(f"Deleting snapshot for LXC {vmid}")
        try:
            upid = self._lxc(vmid).snapshot(SNAPSHOT_NAME).delete()
            self._wait_for_task(upid)
            logger.info(f"Snapshot deleted for LXC {vmid}")
        except Exception as e:
            logger.warning(f"Failed to delete snapshot for LXC {vmid}: {e}")

    def get_container_status(self, vmid: int) -> str:
        status = self._lxc(vmid).status.current.get()
        return status.get("status", "unknown")

    def get_container_ip(self, vmid: int) -> str | None:
        try:
            interfaces = self._lxc(vmid).interfaces.get()
        except Exception:
            return None

        for iface in interfaces:
            name = iface.get("name", "")
            if name in ("eth0", "veth0"):
                inet = iface.get("inet", "")
                if inet and "/" in inet:
                    ip = inet.split("/")[0]
                    if not ip.startswith("127."):
                        return ip
        return None

    def wait_for_ip(self, vmid: int, timeout: int = 60) -> str | None:
        deadline = time.time() + timeout
        delay = 1
        while time.time() < deadline:
            ip = self.get_container_ip(vmid)
            if ip and not ip.startswith("fe80"):
                return ip
            time.sleep(delay)
            delay = min(delay * 1.5, 4)
        return None

    def _wait_for_task(self, upid: str, timeout: int = 120) -> None:
        if not upid:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            task = self._api.nodes(self._node).tasks(upid).status.get()
            if task.get("status") == "stopped":
                if task.get("exitstatus") != "OK":
                    raise RuntimeError(
                        f"Proxmox task failed: {task.get('exitstatus')}"
                    )
                return
            time.sleep(1)
        raise TimeoutError(f"Proxmox task timed out: {upid}")
