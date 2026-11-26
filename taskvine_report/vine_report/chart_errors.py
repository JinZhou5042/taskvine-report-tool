"""Errors raised by revision-pinned chart builders."""


class ChartBuildError(RuntimeError):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.message = message
        self.status = status
