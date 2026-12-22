"""Engine error type and contractual error codes."""


class EngineError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = str(code)
        self.detail = str(detail) if detail is not None else ""
