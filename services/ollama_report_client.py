"""Transporte local de Ollama. No usa proxies, redirecciones ni herramientas."""
from http.client import HTTPConnection, HTTPException
import json


class OllamaReportError(RuntimeError):
    """Fallo recuperable del asistente local."""


class OllamaReportClient:
    MODEL = "qwen3:4b"

    def propose(self, instructions: str, question: str, schema: dict) -> object:
        request = {
            "model": self.MODEL,
            "messages": [{"role": "system", "content": instructions},
                         {"role": "user", "content": question}],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
        }
        connection = HTTPConnection("127.0.0.1", 11434, timeout=90)
        try:
            connection.request("POST", "/api/chat", json.dumps(request), {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 404:
                raise OllamaReportError("Instala qwen3:4b en Ollama para usar el asistente.")
            if response.status != 200:
                raise OllamaReportError("Ollama no pudo procesar la solicitud. Puedes usar los filtros manuales.")
            envelope = json.loads(response.read(65537))
            if envelope.get("model") != self.MODEL or envelope.get("done") is not True or envelope.get("done_reason") == "length":
                raise ValueError("Respuesta incompleta")
            return json.loads(envelope["message"]["content"])
        except TimeoutError as error:
            raise OllamaReportError("Ollama tardó demasiado. Reintenta o usa los filtros manuales.") from error
        except (OSError, HTTPException) as error:
            raise OllamaReportError("No se pudo conectar con Ollama en este PC. Puedes usar los filtros manuales.") from error
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise OllamaReportError("Ollama devolvió una respuesta inválida. Reformula la solicitud.") from error
        finally:
            connection.close()
