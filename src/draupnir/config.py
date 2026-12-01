"""Runtime settings. The only module that reads environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str | None
    discord_token: str | None = None
    discord_users: frozenset[int] = frozenset()

    def require_sec_user_agent(self) -> str:
        """SEC fair-access policy requires a contact User-Agent on every request."""
        if not self.sec_user_agent:
            raise RuntimeError(
                "DRAUPNIR_SEC_USER_AGENT is not set (e.g. 'Draupnir you@example.com'); see .env.example"
            )
        return self.sec_user_agent

    def require_discord(self) -> tuple[str, frozenset[int]]:
        """Bot token and the Discord user IDs the bot answers. Both are required: a bot that answered
        anyone could be made to hammer SEC on someone else's behalf."""
        if not self.discord_token:
            raise RuntimeError("DRAUPNIR_DISCORD_TOKEN is not set; see .env.example")
        if not self.discord_users:
            raise RuntimeError("DRAUPNIR_DISCORD_USERS is not set (comma-separated Discord user IDs); see .env.example")
        return self.discord_token, self.discord_users


def load_settings() -> Settings:
    users = os.environ.get("DRAUPNIR_DISCORD_USERS", "")
    try:
        discord_users = frozenset(int(user) for user in users.replace(",", " ").split())
    except ValueError:
        raise RuntimeError(f"DRAUPNIR_DISCORD_USERS must be Discord user IDs (numbers), got {users!r}") from None
    return Settings(
        sec_user_agent=os.environ.get("DRAUPNIR_SEC_USER_AGENT") or None,
        discord_token=os.environ.get("DRAUPNIR_DISCORD_TOKEN") or None,
        discord_users=discord_users,
    )
