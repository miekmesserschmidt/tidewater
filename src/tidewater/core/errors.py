class RefreshError(Exception):
    """A refresh or command failed; the message is the reason shown on stderr (§3.1)."""


class ConfigError(RefreshError):
    pass


class ProviderError(RefreshError):
    pass


class MissingFileError(RefreshError):
    pass


class InvalidFileError(RefreshError):
    pass
