"""Configuration loader for ARRS.

Loads case configurations and legal theory definitions from YAML files.
"""

import logging
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    "database": {"path": "arrs.db"},
    "ocr": {"enabled": True, "language": "eng"},
    "search": {"semantic_enabled": False, "embedding_model": "all-MiniLM-L6-v2"},
    "claude": {"enabled": False, "model": "claude-sonnet-4-20250514", "api_key": ""},
    "export": {"default_format": "markdown", "obsidian_vault": ""},
}


def load_config(config_path: Optional[str] = None) -> dict:
    """Load the main ARRS configuration."""
    config = dict(DEFAULT_CONFIG)

    if config_path:
        path = Path(config_path)
        if path.exists():
            with open(path) as f:
                user_config = yaml.safe_load(f) or {}
            config = _deep_merge(config, user_config)

    # Also check default locations
    for default_path in ["arrs.yaml", "arrs.yml", ".arrs.yaml"]:
        p = Path(default_path)
        if p.exists():
            with open(p) as f:
                user_config = yaml.safe_load(f) or {}
            config = _deep_merge(config, user_config)
            break

    return config


def load_case_config(config_path: str) -> dict:
    """Load a case-specific configuration."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Case config not found: {config_path}")

    with open(path) as f:
        config = yaml.safe_load(f) or {}

    # Validate required fields
    if "name" not in config:
        raise ValueError("Case config must include 'name'")

    return config


def save_case_config(config: dict, config_path: str):
    """Save a case configuration to YAML."""
    path = Path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        yaml.dump(config, f, default_flow_style=False, sort_keys=False)


def _deep_merge(base: dict, override: dict) -> dict:
    """Deep merge two dictionaries."""
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result
