"""Configuration and profile loading."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config.yml"
PROFILE_DIR = ROOT / "profiles"


class Config:
    def __init__(self, data: dict, profile: dict, configured_profile: str = ""):
        self.data = data
        self.profile = profile
        # The profile the FILE names, which is not always the one running:
        # --profile overrides it. Kept because the difference decides which
        # seen-database a run uses -- see db_path.
        self.configured_profile = configured_profile or (profile or {}).get("key", "")

    # --- plumbing -----------------------------------------------------------
    def get(self, path: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @staticmethod
    def env_list(name: str) -> list[str]:
        return [v.strip() for v in (os.environ.get(name) or "").split(",") if v.strip()]

    # --- frequently used ----------------------------------------------------
    @property
    def output_dir(self) -> Path:
        return Path(os.environ.get("MONITOR_OUTPUT_DIR") or self.get("output.dir", "output"))

    @property
    def db_path(self) -> Path:
        """One database per country, and the configured country keeps its own.

        A shared database across countries is not a tidiness problem, it is a
        correctness one in both directions: Iraq's first run would mark every
        notice NEW that Syria had already seen under a different country, and
        a notice seen once for Lebanon would never be flagged NEW for Syria.
        The configured profile keeps the unsuffixed path so that switching to
        --profile and back does not orphan the history already recorded.
        """
        override = os.environ.get("MONITOR_DB_PATH")
        if override:
            return Path(override)
        configured = self.get("state.db_path", "seen_tenders.db")
        active = (self.profile or {}).get("key", "")
        if not active or active == self.configured_profile:
            return Path(configured)
        path = Path(configured)
        return path.with_name(f"{path.stem}_{active}{path.suffix}")

    @property
    def enabled_portals(self) -> list[str]:
        portals = self.get("portals", {}) or {}
        return [name for name, cfg in portals.items() if (cfg or {}).get("enabled", True)]

    def portal_cfg(self, name: str) -> dict:
        """A portal's settings, with any per-profile map resolved to a value.

        `country_ids: {syria: 2490}` becomes `country_id: 2490` for a Syria
        run and `country_id: None` for any profile the map does not name. The
        portals themselves still read a single `country_id`, so none of them
        -- or their tests -- need to know that per-country ids exist. A
        `country_id` written directly still wins, which keeps an older config
        file working unchanged.
        """
        cfg = dict((self.get("portals", {}) or {}).get(name) or {})
        per_profile = cfg.pop("country_ids", None)
        if per_profile is not None and "country_id" not in cfg:
            cfg["country_id"] = (per_profile or {}).get((self.profile or {}).get("key", ""))
        return cfg

    @property
    def included_link_types(self) -> list[str]:
        return list(self.get("scope.include_link_types", ["inside_syria"]))


def load_profile(key: str = "syria", directory: Optional[Path] = None) -> dict:
    path = (directory or PROFILE_DIR) / f"{key}.yml"
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_config(path: Optional[Path] = None,
                profile: Optional[str] = None) -> Config:
    """Read the config file, optionally running it against another country.

    `profile` is what --profile passes. The config file still decides
    everything else: one file, one set of filters and portals, N countries.
    """
    cfg_path = Path(path or os.environ.get("MONITOR_CONFIG") or DEFAULT_CONFIG)
    with open(cfg_path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    configured = data.get("profile", "syria")
    key = profile or os.environ.get("MONITOR_PROFILE") or configured
    return Config(data, load_profile(key), configured_profile=configured)
