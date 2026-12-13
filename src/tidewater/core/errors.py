class RefreshError(Exception):
    """A refresh or command failed; the message is the reason shown on stderr (§3.1)."""


class ConfigError(RefreshError):
    pass


class ProviderError(RefreshError):
    pass


class InputMissingError(RefreshError):
    """A daemon's input does not exist yet (no wallpaper, no std/location).

    The daemon does not retry on a timer: its watch refreshes once the input
    appears.
    """


class MissingFileError(RefreshError):
    pass


class InvalidFileError(RefreshError):
    pass
