"""DCInside integration errors with code for messages/log classification and retryable for
retry policy.
"""


class DcError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class InvalidDcUrlError(DcError, ValueError):
    """The DC post URL format is invalid."""

    def __init__(self, code: str, message: str):
        super().__init__(code, message, retryable=False)


class DcFetchError(DcError):
    """HTTP failure, blocking or empty response (FETCH_FAILED, FETCH_TIMEOUT, BLOCKED, EMPTY,
    etc.).
    """


class DcParseError(DcError):
    """Unexpected HTML structure prevented parsing; the site structure may have changed."""
