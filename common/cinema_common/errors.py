"""Помилки застосунку; у відповідь ідуть як RFC 9457 Problem Details."""


class AppError(Exception):
    status = 400
    title = "Bad Request"

    def __init__(self, code: str, detail: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.headers = headers


class NotFound(AppError):
    status = 404
    title = "Not Found"


class Conflict(AppError):
    # Порушення інваріанта агрегату або недопустимий перехід стану
    status = 409
    title = "Conflict"


class Unprocessable(AppError):
    # Дані пройшли схему, але порушують правило домену
    status = 422
    title = "Unprocessable Content"


class Forbidden(AppError):
    status = 403
    title = "Forbidden"


class Unauthorized(AppError):
    status = 401
    title = "Unauthorized"


class ServiceUnavailable(AppError):
    status = 503
    title = "Service Unavailable"
