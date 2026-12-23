class SecureError(Exception):
    status_code = 400


class Forbidden(SecureError):
    status_code = 403


class NotFound(SecureError):
    status_code = 404


class Conflict(SecureError):
    status_code = 409


class TooLarge(SecureError):
    status_code = 413


class InvalidInput(SecureError):
    status_code = 422


class IntegrityError_(SecureError):
    """Ciphertext, key or plaintext failed authentication."""
    status_code = 409


class KeyUnavailable(SecureError):
    status_code = 409


class Misconfigured(SecureError):
    status_code = 503
