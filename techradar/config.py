"""Configuration loader."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"

BUCKET_IDS = ("research", "regulatory", "practitioner")


class ChunkingConfig(BaseModel):
    max_tokens: int = 512
    overlap_tokens: int = 100
    encoding: str = "cl100k_base"


class EmbeddingsConfig(BaseModel):
    model: str = "BAAI/bge-small-en-v1.5"
    dimension: int = 384
    batch_size: int = 64


class RerankerConfig(BaseModel):
    model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    top_k: int = 20


class StorageConfig(BaseModel):
    sqlite_path: str = "data/techradar.db"
    qdrant_path: str = "data/qdrant"
    collection_name: str = "techradar_chunks"


class IngestionConfig(BaseModel):
    similarity_threshold: float = 0.92
    request_timeout_seconds: int = 30
    max_retries: int = 3
    batch_commit_size: int = 100


class RetrievalConfig(BaseModel):
    default_top_k: int = 10
    candidate_multiplier: int = 5
    kb_confidence_threshold: float = 0.55


class AgentConfig(BaseModel):
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    web_fallback_enabled: bool = True


class BucketConfig(BaseModel):
    id: str
    label: str
    description: str


class AppConfig(BaseModel):
    name: str = "TechRadar Agent"
    version: str = "1.0.0"


class Settings(BaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    embeddings: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    reranker: RerankerConfig = Field(default_factory=RerankerConfig)
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    buckets: list[BucketConfig] = Field(default_factory=list)


class RuntimeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TECHRADAR_", env_file=".env", extra="ignore")

    github_token: str | None = None
    data_dir: Path = PROJECT_ROOT / "data"


@lru_cache
def load_settings() -> Settings:
    with open(CONFIG_DIR / "settings.yaml") as f:
        return Settings.model_validate(yaml.safe_load(f))


def load_source_config(source: str) -> dict[str, Any]:
    path = CONFIG_DIR / "sources" / f"{source}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Source config not found: {path}")
    with open(path) as f:
        return yaml.safe_load(f)


def resolve_path(relative: str) -> Path:
    runtime = RuntimeSettings()
    base = runtime.data_dir.parent
    return base / relative if not Path(relative).is_absolute() else Path(relative)
