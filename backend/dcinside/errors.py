class InvalidDcUrlError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class DcFetchError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class DcParseError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)
