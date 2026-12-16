"""agent_builder exception hierarchy."""


class KciaError(Exception):
    """Base error for agent_builder."""


class NotImplementedCommandError(KciaError):
    """Raised when a command is still a stub."""
