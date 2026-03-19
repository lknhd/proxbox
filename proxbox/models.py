from dataclasses import dataclass
from datetime import datetime


@dataclass
class User:
    id: int
    username: str
    fingerprint: str
    public_key: str
    created_at: datetime


@dataclass
class Container:
    id: int
    user_id: int
    name: str
    vmid: int
    size: str
    status: str
    ip_address: str | None
    has_snapshot: bool
    created_at: datetime


@dataclass
class ContainerSize:
    name: str
    cores: int
    memory_mb: int
    disk_gb: int


SIZES: dict[str, ContainerSize] = {
    "small": ContainerSize("small", 1, 1024, 8),
    "medium": ContainerSize("medium", 2, 4096, 8),
    "large": ContainerSize("large", 4, 8192, 8),
}
