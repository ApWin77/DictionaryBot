from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    bot_token: str
    openai_api_key: str
    database_path: str = "./data/bot.db"
    pdf_output_dir: str = "./data/pdfs"
    default_timezone: str = "America/New_York"
    log_level: str = "INFO"
    openai_model: str = "gpt-4o-mini"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
