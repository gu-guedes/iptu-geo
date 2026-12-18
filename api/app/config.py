from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://iptu:iptu@localhost:5432/iptu"
    srid_local: int = 31983  # SIRGAS 2000 / UTM 23S
    pasta_dados: str = "/data"  # ortofotos e saídas do voo (montado de ./data)


settings = Settings()
