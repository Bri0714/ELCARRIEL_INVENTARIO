# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""La identidad técnica se obtiene de Windows, nunca de un formulario."""

from abc import ABC, abstractmethod
import os

from history_errors import HistoryValidationError
from history_models import Actor


class ActorProvider(ABC):
    @abstractmethod
    def current(self) -> Actor:
        raise NotImplementedError


class WindowsActorProvider(ActorProvider):
    def current(self) -> Actor:
        if os.name != "nt":
            raise HistoryValidationError("No se pudo identificar la cuenta de Windows.")
        try:
            import ctypes
            from ctypes import wintypes
            library = ctypes.WinDLL("secur32", use_last_error=True)
            function = library.GetUserNameExW
            function.argtypes = [ctypes.c_int, wintypes.LPWSTR, ctypes.POINTER(wintypes.ULONG)]
            function.restype = wintypes.BOOLEAN
            size = wintypes.ULONG(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not function(2, buffer, ctypes.byref(size)):  # NameSamCompatible: dominio\cuenta.
                raise OSError(ctypes.get_last_error())
            actor = Actor("windows", buffer.value.casefold(), buffer.value, "Windows.GetUserNameExW")
            actor.validate()
            return actor
        except (OSError, AttributeError) as error:
            raise HistoryValidationError("No se pudo identificar tu cuenta de Windows. No se registró la operación.") from error
