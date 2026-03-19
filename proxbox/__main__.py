import asyncio
import logging
import sys
from pathlib import Path

from .config import load_config
from .container_manager import ContainerManager
from .db import Database
from .proxmox_client import ProxmoxClient
from .ssh_gateway import start_gateway
from .ssh_proxy import SSHProxy
from .user_manager import UserManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("proxbox")


async def main() -> None:
    config = load_config()

    # Validate SSH keys exist
    host_key = Path(config.gateway.host_key_path)
    gateway_key = Path(config.gateway.gateway_key_path)

    if not host_key.exists():
        logger.error(
            f"SSH host key not found: {host_key}\n"
            f"Generate one with: ssh-keygen -t ed25519 -f {host_key} -N ''"
        )
        sys.exit(1)

    if not gateway_key.exists():
        logger.error(
            f"Gateway SSH key not found: {gateway_key}\n"
            f"Generate one with: ssh-keygen -t ed25519 -f {gateway_key} -N ''"
        )
        sys.exit(1)

    # Read the gateway public key (to inject into containers)
    gateway_pub_key = (gateway_key.with_suffix(".pub")).read_text().strip()

    # Initialize components
    db = Database(config.gateway.db_path)
    await db.initialize()

    proxmox = ProxmoxClient(config.proxmox)
    user_manager = UserManager(db)
    container_manager = ContainerManager(db, proxmox, config.proxmox)
    container_manager.set_gateway_public_key(gateway_pub_key)
    ssh_proxy = SSHProxy(container_manager, config.gateway.gateway_key_path)

    # Start the SSH gateway
    server = await start_gateway(
        config.gateway, container_manager, user_manager, ssh_proxy
    )

    logger.info("Proxbox is ready.")
    logger.info(f"Connect with: ssh -p {config.gateway.port} <this-host> help")

    # Run forever
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        pass
    finally:
        server.close()
        await db.close()
        logger.info("Proxbox shut down.")


def run() -> None:
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
