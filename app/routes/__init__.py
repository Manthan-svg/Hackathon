"""Shared errors for the page reader."""


class PageError(Exception):
    def __init__(self, status, code, message, suggestion="Try another page.", *, upstream_status=None):
        self.upstream_status = upstream_status
        super().__init__(message)
        self.status = status
        self.code = code
        self.suggestion = suggestion
