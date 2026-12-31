"""Runtime settings. The only module that reads environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path

GRAHAM_FINDER_FILE = Path.home() / ".draupnir" / "graham-finder.json"      # the last search's results


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str | None
    discord_token: str | None = None
    discord_users: frozenset[int] = frozenset()
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = field(default=None, repr=False)
    email_to: str | None = None
    fred_api_key: str | None = field(default=None, repr=False)
    openfigi_api_key: str | None = field(default=None, repr=False)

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

    def require_email(self) -> "EmailSettings":
        """SMTP server, login and default recipient for `!email` (`!email TICKER ADDRESS` names another)."""
        missing = [name for name, value in (("DRAUPNIR_SMTP_USER", self.smtp_user),
                                            ("DRAUPNIR_SMTP_PASSWORD", self.smtp_password),
                                            ("DRAUPNIR_EMAIL_TO", self.email_to)) if not value]
        if missing:
            raise RuntimeError(f"Email is not set up: add {', '.join(missing)} to .env (see .env.example).")
        return EmailSettings(self.smtp_host, self.smtp_port, self.smtp_user, self.smtp_password, self.email_to)


@dataclass(frozen=True)
class EmailSettings:
    host: str
    port: int
    user: str
    password: str = field(repr=False)
    to: str


def load_settings() -> Settings:
    users = os.environ.get("DRAUPNIR_DISCORD_USERS", "")
    try:
        discord_users = frozenset(int(user) for user in users.replace(",", " ").split())
    except ValueError:
        raise RuntimeError(f"DRAUPNIR_DISCORD_USERS must be Discord user IDs (numbers), got {users!r}") from None
    port = os.environ.get("DRAUPNIR_SMTP_PORT") or "587"
    try:
        smtp_port = int(port)
    except ValueError:
        raise RuntimeError(f"DRAUPNIR_SMTP_PORT must be a number, got {port!r}") from None
    return Settings(
        sec_user_agent=os.environ.get("DRAUPNIR_SEC_USER_AGENT") or None,
        discord_token=os.environ.get("DRAUPNIR_DISCORD_TOKEN") or None,
        discord_users=discord_users,
        smtp_host=os.environ.get("DRAUPNIR_SMTP_HOST") or "smtp.gmail.com",
        smtp_port=smtp_port,
        smtp_user=os.environ.get("DRAUPNIR_SMTP_USER") or None,
        smtp_password=os.environ.get("DRAUPNIR_SMTP_PASSWORD") or None,
        email_to=os.environ.get("DRAUPNIR_EMAIL_TO") or None,
        fred_api_key=os.environ.get("DRAUPNIR_FRED_API_KEY") or None,
        openfigi_api_key=os.environ.get("DRAUPNIR_OPENFIGI_API_KEY") or None,
    )
