from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).parent.resolve()


class Settings(BaseSettings):
    base_dir: Path = BASE_DIR
    notes_dir: Path = BASE_DIR / "meeting-notes"
    db_path: Path = BASE_DIR / "agent.db"
    mcp_transport: str = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8000
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def resolve_safe_note_path(self, raw_path: str) -> Path:
        """Resolve a user-supplied file path safely inside the workspace."""
        clean = raw_path.strip()
        if not clean:
            raise ValueError("File path cannot be empty.")

        candidate_input = Path(clean)
        if candidate_input.is_absolute():
            resolved = candidate_input.resolve()
            if not resolved.is_relative_to(self.base_dir.resolve()):
                raise ValueError(
                    f"Access denied: '{raw_path}' escapes the workspace directory."
                )
            if not resolved.is_file():
                raise FileNotFoundError(f"File not found: '{raw_path}'.")
            return resolved

        workspace_candidate = (self.base_dir / candidate_input).resolve()
        if not workspace_candidate.is_relative_to(self.base_dir.resolve()):
            raise ValueError(
                f"Access denied: '{raw_path}' escapes the workspace directory."
            )
        if workspace_candidate.is_file():
            return workspace_candidate

        notes_candidate = (self.notes_dir / candidate_input).resolve()
        if not notes_candidate.is_relative_to(self.notes_dir.resolve()):
            raise ValueError(
                f"Access denied: '{raw_path}' escapes the notes directory."
            )
        if notes_candidate.is_file():
            return notes_candidate

        raise FileNotFoundError(f"File not found: '{raw_path}'.")


settings = Settings()
