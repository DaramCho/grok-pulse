"""Expected failures raised by the CLI and the xAI client."""


class PulseError(Exception):
    """Base class for errors the CLI should print and exit on."""


class ConfigError(PulseError):
    """Invalid flags, config files, or environment."""


class PulseAPIError(PulseError):
    """The xAI API returned an error response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class PulseTimeoutError(PulseError):
    """The xAI API did not respond before the timeout, including after retries."""


class PulseTransportError(PulseError):
    """A network failure occurred before an HTTP response arrived."""


class PulseParseError(PulseError):
    """The API response was not a briefing we could parse."""
