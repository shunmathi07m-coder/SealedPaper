class VGError(Exception):
    status_code = 400
    code = "invalid_request"

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class NotFound(VGError):
    status_code, code = 404, "not_found"


class Conflict(VGError):
    status_code, code = 409, "conflict"


class Forbidden(VGError):
    status_code, code = 403, "forbidden"


class Unavailable(VGError):
    status_code, code = 503, "unavailable"
