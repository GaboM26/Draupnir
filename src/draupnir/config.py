"""Runtime settings. The only module that reads environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str | None

    def require_sec_user_agent(self) -> str:
        """SEC fair-access policy requires a contact User-Agent on every request."""
        if not self.sec_user_agent:
            raise RuntimeError(
                "DRAUPNIR_SEC_USER_AGENT is not set (e.g. 'Draupnir you@example.com'); see .env.example"
            )
        return self.sec_user_agent


def load_settings() -> Settings:
    return Settings(sec_user_agent=os.environ.get("DRAUPNIR_SEC_USER_AGENT") or None)
