"""跨服务基础环境变量模型（纯轻量配置，不引入重依赖）。"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://app_runtime:change_me@127.0.0.1:6432/app_db"
    direct_database_url: str = "postgresql+asyncpg://app_migrator:change_me@127.0.0.1:15432/app_db"
    valkey_url: str = "redis://127.0.0.1:16379/0"
    openfga_api_url: str = "http://127.0.0.1:8082"
    openfga_preshared_key: str = ""
    openfga_store_id: str = ""
    openfga_model_id: str = ""
