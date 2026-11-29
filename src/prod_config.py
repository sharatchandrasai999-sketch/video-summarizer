"""Settings for the production layer only (Phase 1).

The app's own Settings (config.py) are untouched. These cover the
new layer: log level and whether the pipeline verifies a finished
job before marking it done.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class ProdSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VIDEOSUM_")

    log_level: str = "INFO"
    verify_on_complete: bool = True
    database_path: str = "data/videosum.db"


prod_settings = ProdSettings()
