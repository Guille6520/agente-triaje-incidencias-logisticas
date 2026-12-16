from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    groq_api_key: str = ""

    # Clef (Cloudflare Workers AI): segunda opinion con probabilidades, solo se usa en los scripts de evaluacion por ahora
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    # apagado = no se llama a Clef; sombra = se llama y se guarda la opinion, sin influir en el enrutado
    clef_modo: str = "apagado"
    clef_umbral: float = 0.5
    modelo_llm: str = "openai/gpt-oss-120b"

    # Datos de negocio (pedidos, incidencias), via SQLAlchemy
    database_url: str = "sqlite:///./triaje.db"

    # Cadena de conexion a pelo (sin +psycopg) para el checkpointer de LangGraph -- solo aplica con Postgres
    postgres_dsn: str = ""

    review_username: str = "admin"
    review_password: str = "cambia-esto"

    secret_key: str = "cambia-esto-en-produccion"

    # Devoluciones (proceso duradero con DBOS). Vacio = el Postgres de POSTGRES_DSN, o SQLite en local.
    dbos_database_url: str = ""
    # Por encima de este importe, ademas del revisor tiene que aprobar un supervisor (otra persona).
    umbral_doble_aprobacion: float = 500.0
    supervisor_username: str = "supervisor"
    supervisor_password: str = "cambia-esto-supervisor"
    # Cuanto se espera a que el almacen confirme que ha llegado la mercancia, y al supervisor.
    espera_almacen_segundos: float = 7 * 24 * 3600
    espera_supervisor_segundos: float = 2 * 24 * 3600
    # Primer reintento ante un fallo del transportista o de la pasarela (luego se dobla).
    reintento_segundos: float = 2.0

    @property
    def dbos_url(self) -> str:
        if self.dbos_database_url:
            return self.dbos_database_url
        if self.postgres_dsn:
            return self.postgres_dsn
        return "sqlite:///./dbos_triaje.sqlite"


settings = Settings()
