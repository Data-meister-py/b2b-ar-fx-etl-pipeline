from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

# Project root directory (b2b-ar-fx-etl-pipeline/)
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env if present
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class PostgresConfig:
    host: str
    port: int
    dbname: str
    user: str
    password: str

    @property
    def dsn(self) -> str:
        return (
            f"host={self.host} port={self.port} "
            f"dbname={self.dbname} user={self.user} password={self.password}"
        )


@dataclass(frozen=True)
class PipelineConfig:
    postgres: PostgresConfig
    base_currency: str
    raw_data_dir: Path
    rejected_data_dir: Path
    fx_api_url: str
    request_timeout: int


def get_config() -> PipelineConfig:
    """Load and validate pipeline configuration from environment variables."""
    password = os.getenv("PG_PASSWORD", "")
    if not password or password == "change_me":
        raise ValueError(
            "PG_PASSWORD is missing or still set to 'change_me'. "
            "Update your local .env file before running the pipeline."
        )

    pg_cfg = PostgresConfig(
        host=os.getenv("PG_HOST", "localhost"),
        port=int(os.getenv("PG_PORT", "5432")),
        dbname=os.getenv("PG_DATABASE", "b2b_ar_fx_db"),
        user=os.getenv("PG_USER", "postgres"),
        password=password,
    )

    return PipelineConfig(
        postgres=pg_cfg,
        base_currency=os.getenv("BASE_CURRENCY", "USD").upper(),
        raw_data_dir=BASE_DIR / "data" / "raw",
        rejected_data_dir=BASE_DIR / "data" / "rejected",
        fx_api_url=os.getenv(
            "FX_API_URL", "https://api.frankfurter.app/latest"
        ),
        request_timeout=int(os.getenv("REQUEST_TIMEOUT", "15")),
    )