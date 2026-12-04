"""Identidad del intento: mismo contenido conserva el token hasta confirmar."""

from uuid import uuid4
from history_models import digest


class AssetRequest:
    def __init__(self):
        self._digest = None
        self._operation_id = None

    def identify(self, payload):
        fingerprint = digest(payload)
        if fingerprint != self._digest:
            self._digest = fingerprint
            self._operation_id = str(uuid4())
        return self._operation_id

    def clear(self):
        self._digest = None
        self._operation_id = None
