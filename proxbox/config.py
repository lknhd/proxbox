import os
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class ProxmoxConfig:
    host: str
    port: int
    user: str
    token_name: str
    token_value: str
    node: str
    verify_ssl: bool
    storage: str
    template: str
    bridge: str
    vmid_start: int
    vmid_end: int


@dataclass
class GatewayConfig:
    host: str
    port: int
    host_key_path: str
    gateway_key_path: str
    db_path: str


@dataclass
class Config:
    proxmox: ProxmoxConfig
    gateway: GatewayConfig


def load_config(path: str | None = None) -> Config:
    if path is None:
        path = os.environ.get("PROXBOX_CONFIG", "config.yaml")

    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(config_path) as f:
        raw = yaml.safe_load(f)

    px = raw["proxmox"]
    gw = raw["gateway"]

    return Config(
        proxmox=ProxmoxConfig(
            host=px["host"],
            port=px.get("port", 8006),
            user=px["user"],
            token_name=px["token_name"],
            token_value=px["token_value"],
            node=px["node"],
            verify_ssl=px.get("verify_ssl", False),
            storage=px["storage"],
            template=px["template"],
            bridge=px["bridge"],
            vmid_start=px.get("vmid_start", 5000),
            vmid_end=px.get("vmid_end", 5999),
        ),
        gateway=GatewayConfig(
            host=gw.get("host", ""),
            port=gw.get("port", 2222),
            host_key_path=gw["host_key_path"],
            gateway_key_path=gw["gateway_key_path"],
            db_path=gw.get("db_path", "./proxbox.db"),
        ),
    )
