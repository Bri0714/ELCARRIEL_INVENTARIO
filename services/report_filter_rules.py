"""Reglas de calendario y estados para los filtros de la conversación."""
from calendar import monthrange
from datetime import date, timedelta
import re
import unicodedata

from models import DisponibilidadActivo, EstadoAsignacion, EstadoPrestamo


SOURCE_STATES = {"inventory": DisponibilidadActivo, "assignments": EstadoAsignacion, "loans": EstadoPrestamo}
STATE_TERMS = {
    "inventory": {
        "Disponible": r"disponibles?",
        "En bodega": r"en bodega",
        "Asignado": r"asignad[oa]s?",
        "En préstamo": r"en prestamos?",
        "En reparación": r"en reparacion",
        "Dado de baja": r"dad[oa]s? de baja",
        "Extraviado": r"extraviad[oa]s?",
    },
    "assignments": {
        "Activa": r"activ[oa]s?",
        "Devuelta": r"devuelt[oa]s?",
        "Cancelada": r"cancelad[oa]s?",
        "Cerrada por baja": r"cerrad[oa]s? por baja",
    },
    "loans": {
        "Activo": r"activ[oa]s?",
        "Vencido": r"vencid[oa]s?",
        "Entregado": r"entregad[oa]s?",
    },
}


class FilterClarification(ValueError):
    """El filtro necesita una aclaración antes de consultar."""


def normalize(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value.casefold())
                   if not unicodedata.combining(char))


def canonical_state(source: str, value: str) -> str:
    if not value:
        return ""
    allowed = SOURCE_STATES.get(source, ())
    for state in allowed:
        if normalize(str(state)) == normalize(value):
            return str(state)
    raise ValueError("Selecciona un estado o disponibilidad válido para la fuente elegida.")


def requested_state(source: str, question: str, proposed: str) -> str:
    """Solo aplica estados válidos respaldados por la solicitud."""
    text = normalize(question)
    terms = STATE_TERMS.get(source, {})
    states = {state for state, pattern in terms.items() if re.search(rf"\b{pattern}\b", text)}
    has_negative_state = any(re.search(rf"\b(?:no|sin|excepto)\s+{pattern}\b", text)
                             for pattern in terms.values())
    if len(states) > 1 or has_negative_state:
        raise FilterClarification("Indica un solo estado o disponibilidad para este informe.")
    if states:
        return states.pop()
    if source == "assignments" and re.search(r"\bquien\s+(?:lo\s+)?tiene\s+asignad[oa]\b", text):
        return EstadoAsignacion.ACTIVA.value
    if proposed:
        canonical_state(source, proposed)
    return ""


def relative_dates(question: str, source: str, today: date) -> tuple[str, str] | None:
    """Resuelve períodos inclusivos en el calendario local de la aplicación."""
    text = normalize(question)
    ranges = []
    days = re.findall(r"\bultim[oa]s\s+(\d{1,4})\s+dias\b", text)
    for amount in days:
        count = int(amount)
        if not 1 <= count <= 3660:
            raise FilterClarification("Indica un período válido de hasta 3.660 días.")
        ranges.append((today-timedelta(days=count-1), today))
    week = today - timedelta(days=today.weekday())
    if re.search(r"\besta semana\b", text):
        ranges.append((week, week+timedelta(days=6)))
    if re.search(r"\b(?:la )?semana (?:pasada|anterior)\b", text):
        ranges.append((week-timedelta(days=7), week-timedelta(days=1)))
    if re.search(r"\b(?:este mes|mes actual)\b", text):
        ranges.append((today.replace(day=1), today.replace(day=monthrange(today.year, today.month)[1])))
    if re.search(r"\b(?:el )?mes (?:pasado|anterior)\b", text):
        last = today.replace(day=1)-timedelta(days=1)
        ranges.append((last.replace(day=1), last))
    if not ranges and source not in ("inventory", "overdue"):
        for word, delta in (("hoy", 0),("ayer", -1),("mañana", 1)):
            if re.search(rf"\b{normalize(word)}\b", text):
                day = today + timedelta(days=delta)
                ranges.append((day, day))
    if len(set(ranges)) > 1:
        raise FilterClarification("Encontré más de un período. Indica cuál quieres consultar.")
    return tuple(day.isoformat() for day in ranges[0]) if ranges else None


def asks_due_today(question: str) -> bool:
    text = normalize(question)
    return bool(re.search(r"\bprestamos?\b", text) and re.search(r"\bvencen? hoy\b", text))
