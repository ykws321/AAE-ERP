"""Ошибка API с кодом. Ответ всегда имеет вид {"error": "<код>"}."""


class ApiProblem(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code
