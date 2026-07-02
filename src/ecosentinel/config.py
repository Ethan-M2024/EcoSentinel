from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="ECOSENTINEL_",
        case_sensitive=False,
    )

    db_path: str = "./ecosentinel.duckdb"
    data_dir: str = "./data"
    stac_url: str = "https://earth-search.aws.element84.com/v1"
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    @property
    def raw_dir(self) -> Path:
        return Path(self.data_dir) / "raw"

    @property
    def processed_dir(self) -> Path:
        return Path(self.data_dir) / "processed"

    @property
    def models_dir(self) -> Path:
        return Path(self.data_dir) / "models"

    def ensure_dirs(self):
        for d in [self.raw_dir, self.processed_dir, self.models_dir]:
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()
