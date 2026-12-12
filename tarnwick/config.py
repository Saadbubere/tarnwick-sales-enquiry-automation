"""Application settings (environment variables) and routing configuration loader."""
from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Settings(BaseModel):
    db_path: Path = Field(default=PROJECT_ROOT / "data" / "tarnwick.db")
    routing_config_path: Path = Field(default=PROJECT_ROOT / "config" / "routing_rules.json")
    anthropic_api_key: str | None = None
    llm_model: str = "claude-opus-5-5"
    use_llm: str = "auto"  # auto | on | off
    log_level: str = "INFO"

    @property
    def llm_enabled(self) -> bool:
        if self.use_llm == "off":
            return False
        return bool(self.anthropic_api_key)


def _resolve(path_str: str | None, default: Path) -> Path:
    if not path_str:
        return default
    p = Path(path_str)
    return p if p.is_absolute() else PROJECT_ROOT / p


def get_settings() -> Settings:
    return Settings(
        db_path=_resolve(os.getenv("TARNWICK_DB_PATH"), PROJECT_ROOT / "data" / "tarnwick.db"),
        routing_config_path=_resolve(
            os.getenv("TARNWICK_ROUTING_CONFIG"), PROJECT_ROOT / "config" / "routing_rules.json"
        ),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        llm_model=os.getenv("TARNWICK_LLM_MODEL", "claude-opus-5-5"),
        use_llm=os.getenv("TARNWICK_USE_LLM", "auto").strip().lower(),
        log_level=os.getenv("TARNWICK_LOG_LEVEL", "INFO"),
    )


# ---------------------------------------------------------------- routing config
class Person(BaseModel):
    name: str
    role: str = ""
    email: str = ""
    services: list[str] = Field(default_factory=list)


class Geography(BaseModel):
    reference_name: str
    reference_lat: float
    reference_lon: float
    radius_miles: float = 60
    borderline_margin_miles: float = 6


class ThresholdRule(BaseModel):
    estimator: str
    max_value_gbp: float | None = None
    min_value_gbp: float | None = None


class RoutingConfig(BaseModel):
    company_name: str
    office_phone: str
    office_phone_confirmed: bool = False
    service_desk: dict[str, str]
    sales_director: dict[str, str]
    estimators: dict[str, Person]
    small_works: ThresholdRule
    large_projects: ThresholdRule
    small_works_overrides_discipline: bool = True
    geography: Geography
    sla_minutes: int = 60
    draft_only_mode: bool = True

    def estimator_name(self, key: str | None) -> str | None:
        if key is None:
            return None
        if key in self.estimators:
            return self.estimators[key].name
        if key == self.sales_director.get("key"):
            return self.sales_director["name"]
        if key == "service_desk":
            return self.service_desk["name"]
        return key


def load_routing_config(path: Path | None = None) -> RoutingConfig:
    path = path or get_settings().routing_config_path
    with open(path, encoding="utf-8") as fh:
        raw: dict[str, Any] = json.load(fh)
    raw = {k: v for k, v in raw.items() if not k.startswith("_")}
    return RoutingConfig.model_validate(raw)


@lru_cache(maxsize=1)
def default_routing_config() -> RoutingConfig:
    return load_routing_config()


def configure_logging(level: str | None = None) -> None:
    logging.basicConfig(
        level=getattr(logging, (level or get_settings().log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
