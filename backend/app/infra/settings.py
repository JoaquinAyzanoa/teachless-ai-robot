"""Typed settings read from the repository's dotenv file."""

from pathlib import Path

from pydantic import Field, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class LocalSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
        hide_input_in_errors=True,
    )


class ServiceSettings(LocalSettings):
    data_dir: Path = Field(ROOT / "data", validation_alias="TEACHLESS_DATA_DIR")
    bolt_uri: str = Field("bolt://127.0.0.1:7687", validation_alias="TEACHLESS_BOLT_URI")
    instance_id: str = Field("", validation_alias="TEACHLESS_INSTANCE_ID")
    cad_max_attempts: PositiveInt = Field(6, validation_alias="TEACHLESS_CAD_MAX_ATTEMPTS")


class ClaudeSettings(LocalSettings):
    api_key: SecretStr = Field(validation_alias="CLAUDE_API_KEY", min_length=1)
    model: str = Field(validation_alias="CLAUDE_API_MODEL", min_length=1)
    max_tokens: PositiveInt = Field(validation_alias="CLAUDE_API_MAX_TOKENS")


class SemvecSettings(LocalSettings):
    embed_model: str = Field(validation_alias="SEMVEC_EMBED_MODEL", min_length=1)
    embed_dimension: PositiveInt = Field(validation_alias="SEMVEC_EMBED_DIMENSION")
    embed_device: str = Field(validation_alias="SEMVEC_EMBED_DEVICE", min_length=1)
    short_term_size: PositiveInt = Field(validation_alias="SEMVEC_SHORT_TERM_SIZE")
    medium_term_size: PositiveInt = Field(validation_alias="SEMVEC_MEDIUM_TERM_SIZE")
    long_term_size: PositiveInt = Field(validation_alias="SEMVEC_LONG_TERM_SIZE")
    license_key: SecretStr = Field(validation_alias="SEMVEC_LICENSE_KEY", min_length=1)
