"""Planea consultas autorizadas y compone resultados para la plantilla PDF."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
import re

from repositories.conversation_report_repository import SOURCES, SQLiteConversationReportRepository
from services.ollama_report_client import OllamaReportClient, OllamaReportError
from services.report_filter_rules import FilterClarification, asks_due_today, canonical_state, relative_dates, requested_state
from services.report_service import COLOMBIA, Report, ReportColumn


@dataclass(frozen=True)
class QueryPlan:
    source: str
    start: str = ""
    end: str = ""
    code: str = ""
    search: str = ""
    state: str = ""
    columns: tuple[str, ...] = ()
    group: str = ""


@dataclass(frozen=True)
class ConversationReply:
    message: str
    report: Report | None = None


FIELDS = ("source", "start", "end", "code", "search", "state", "group", "message")
MODES = ("report", "clarify", "unsupported")
SCHEMA = {"type":"object","properties":{
    **{key:{"type":"string","maxLength":240} for key in FIELDS},
    "source":{"enum":["", *SOURCES]},
    "start":{"type":"string","pattern":r"^(|[0-9]{4}-[0-9]{2}-[0-9]{2})$"},
    "end":{"type":"string","pattern":r"^(|[0-9]{4}-[0-9]{2}-[0-9]{2})$"},
    "mode":{"enum":list(MODES)}, "columns":{"type":"array","maxItems":9,
        "items":{"enum":sorted({key for source in SOURCES.values() for key,_,_ in source.fields})}},
}, "required":[*FIELDS,"mode","columns"],"additionalProperties":False}
WRITE = re.compile(r"^(?:por favor[, ]+)?(?:registra|crea|modifica|actualiza|elimina|borra|cancela|devuelve|asigna)\b", re.I)
EXPLICIT_CODE = re.compile(r"\b[A-Z]{2,10}(?:-[A-Z0-9]{2,15})*-\d{1,12}\b", re.I)


class ConversationReportService:
    def __init__(self, client: OllamaReportClient, repository: SQLiteConversationReportRepository):
        self.client = client
        self.repository = repository

    def manual_options(self):
        """Fuentes y campos autorizados, compartidos con la consulta asistida."""
        return {
            key: (source.title.removeprefix("Informe de ").capitalize(),
                  tuple((field, label) for field, label, _ in source.fields),
                  source.status_field is not None, dict((field, label) for field, label, _ in source.fields)[
                      {"overdue": "due", "due": "due", "loan_returns": "returned",
                       "assignment_returns": "closed"}.get(key, "date")])
            for key, source in SOURCES.items()
        }

    def manual(self, source, start="", end="", search="", code="", state="", group="", *, now=None):
        """Construye el mismo informe directamente desde los filtros del formulario."""
        if source not in SOURCES:
            raise ValueError("Selecciona una fuente de informe válida.")
        start, end, search, code, state, group = (
            value.strip() for value in (start, end, search, code, state, group)
        )
        try:
            for value in (start, end):
                if value and date.fromisoformat(value).isoformat() != value:
                    raise ValueError
        except ValueError:
            raise ValueError("Escribe las fechas en formato AAAA-MM-DD.") from None
        if start and end and start > end:
            raise ValueError("La fecha inicial debe ser anterior o igual a la final.")
        definition = SOURCES[source]
        if group and group not in {key for key, _, _ in definition.fields}:
            raise ValueError("La agrupación no está disponible para esa fuente.")
        if state and not definition.status_field:
            raise ValueError("La fuente seleccionada no admite filtro de estado.")
        state = canonical_state(source, state)
        if len(search) > 200 or len(code) > 64 or len(state) > 64:
            raise ValueError("Revisa la longitud de los filtros.")
        plan = QueryPlan(source, start, end, code.upper(), search, state, group=group)
        return self._report(plan, (now or datetime.now(COLOMBIA)).astimezone(COLOMBIA)).report

    def ask(self, question: str, previous: str = "", *, now: datetime | None = None) -> ConversationReply:
        question = question.strip()
        if not 1 <= len(question) <= 1000:
            raise ValueError("Escribe una solicitud de entre 1 y 1000 caracteres.")
        if WRITE.match(question):
            return ConversationReply("Puedo consultar y preparar informes. Realiza los cambios desde el módulo correspondiente.")
        now = (now or datetime.now(COLOMBIA)).astimezone(COLOMBIA)
        catalog = "\n".join(f"{key}: {value.title}; columnas {', '.join(field[0] for field in value.fields)}"
                            for key,value in SOURCES.items())
        instructions = f"""Planifica consultas de solo lectura para EL CARRIEL en español. Hoy: {now.date()} (Colombia).
Fuentes autorizadas:
{catalog}
Elige exactamente una fuente. entries usa fecha de registro; retirements usa eventos de baja auditados.
¿Quién tiene asignado un activo? usa assignments, estado Activa. ¿Dónde está? usa inventory y área.
Devoluciones: pregunta si son de préstamo o asignación cuando el contexto no lo diga.
overdue usa fecha de vencimiento; due usa fecha prevista: para hoy, start=end=hoy.
start/end son fechas ISO inclusivas. Si la solicitud no indica período, ambos son "". Mes pasado es mes calendario anterior.
code debe ser el código literal indicado (o vacío), search el nombre/área o descripción literal (o vacío).
state es un estado exacto del sistema o vacío. columns son las claves autorizadas; [] usa las predeterminadas.
group es una clave autorizada para agrupar y contar filas, o vacío. No inventes fechas, códigos ni filtros.
Si hay ambigüedad usa clarify y pregunta en message. Para consultas ajenas, escrituras, cruces entre fuentes,
cortes históricos u operaciones sin datos habilitados usa unsupported. No generes SQL, código ni resultados.
Devuelve todos los campos. Ejemplo sin fechas para "inventario del activo TIC-PER-001":
{{"mode":"report","source":"inventory","start":"","end":"","code":"TIC-PER-001","search":"","state":"","columns":[],"group":"","message":""}}"""
        user_text = f"Contexto de solicitud anterior: {previous[:1000]}\nNueva solicitud: {question}" if previous else question
        raw = self.client.propose(instructions, user_text, SCHEMA)
        plan = self._parse(raw, user_text, question, today=now.date())
        if isinstance(plan, ConversationReply):
            return plan
        return self._report(plan, now)

    def _parse(self, raw, question, latest, *, today=None):
        try:
            if not isinstance(raw, dict) or set(raw) != {*FIELDS,"mode","columns"} or raw["mode"] not in MODES:
                raise ValueError
            if any(not isinstance(raw[field], str) or len(raw[field]) > 240 for field in FIELDS):
                raise ValueError
            if raw["mode"] == "unsupported":
                return ConversationReply("Puedo preparar reportes de inventario, entradas, bajas, asignaciones, préstamos y devoluciones. Reformula tu solicitud para una de esas fuentes.")
            if raw["mode"] == "clarify":
                return ConversationReply(raw["message"].strip() or "¿Qué activo, período o tipo de operación quieres consultar?")
            source_key = raw["source"]
            if source_key in ("loans", "overdue", "due") and asks_due_today(latest):
                source_key = "due"
            source = SOURCES[source_key]
            columns = raw["columns"]
            allowed = {key for key, _, _ in source.fields}
            if not isinstance(columns, list) or len(columns) > 9 or any(not isinstance(key,str) or key not in allowed for key in columns):
                raise ValueError
            start,end,code,search,state,group = (raw[key].strip() for key in ("start","end","code","search","state","group"))
            # fix: las fechas relativas y estados explícitos prevalecen sobre la propuesta del modelo.
            period = relative_dates(latest, source_key, today or datetime.now(COLOMBIA).date())
            if period:
                start, end = period
            state = requested_state(source_key, latest, state)
            # fix: conservar el código explícito aunque Ollama omita ese filtro.
            codes = {match.upper() for match in EXPLICIT_CODE.findall(latest)}
            if len(codes) > 1:
                return ConversationReply("Especifica un solo código por consulta para identificar el registro.")
            if codes:
                code = codes.pop()
            if code and code.casefold() == search.casefold():
                search = ""
            for value in (start,end):
                if value and date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            if start and end and start > end or group and group not in allowed or state and not source.status_field:
                raise ValueError
            if (code and code.casefold() not in question.casefold()) or (search and search.casefold() not in question.casefold()):
                raise ValueError
            return QueryPlan(source_key,start,end,code.upper(),search,state,tuple(dict.fromkeys(columns)),group)
        except FilterClarification as error:
            return ConversationReply(str(error))
        except (TypeError, ValueError, KeyError) as error:
            raise OllamaReportError("No pude validar la consulta. Prueba indicando el módulo, el código del activo o un período explícito.") from error

    def _report(self, plan, now):
        source = SOURCES[plan.source]
        records = self.repository.collect(plan, now.date().isoformat())
        labels = {key: label for key,label,_ in source.fields}
        keys = plan.columns or tuple(labels)
        if plan.group:
            counts = Counter(str(record[plan.group] or "Sin dato") for record in records)
            rows = tuple((value,str(count)) for value,count in sorted(counts.items(), key=lambda item:(-item[1],item[0])))
            columns = (ReportColumn(labels[plan.group], 3), ReportColumn("Registros", 1, "RIGHT"))
        else:
            rows = tuple(tuple(str(record[key]) if record[key] not in (None,"") else "—" for key in keys) for record in records)
            columns = tuple(ReportColumn(labels[key], 2 if key in ("asset","details") else 1) for key in keys)
        filters = tuple(f"{label}: {value}" for label,value in (
            ("Desde",plan.start),("Hasta",plan.end),("Código",plan.code),("Coincidencia",plan.search),
            ("Estado",plan.state),("Agrupado por",labels.get(plan.group,"")),
        ) if value) or ("Sin filtros adicionales",)
        criterion = ("Bajas registradas en Historial desde que existe auditoría."
                     if plan.source=="retirements" else "Datos registrados en EL CARRIEL al momento de la consulta.")
        metrics = [("Registros",str(len(records))),("Fecha de corte",now.strftime("%d/%m/%Y"))]
        if "quantity" in labels:
            metrics.insert(1,("Unidades",str(sum(record["quantity"] for record in records))))
        report = Report(source.title, "Consulta del asistente", source.label, now, filters, tuple(metrics),
                        columns,rows,criterion,"Resultados","No hay resultados para los filtros aplicados.")
        message = (f"Encontré {len(records)} registro(s). Fuente: {source.label}."
                   if records else f"No encontré registros con esos filtros. Fuente: {source.label}.")
        return ConversationReply(message, report)
