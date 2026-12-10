"""Fuentes autorizadas para reportes conversacionales de solo lectura."""
from dataclasses import dataclass
from pathlib import Path

from repositories.history_connection import connection


@dataclass(frozen=True)
class Source:
    title: str
    label: str
    fields: tuple[tuple[str, str, str], ...]
    table: str
    date_field: str
    code_fields: tuple[str, ...]
    search_fields: tuple[str, ...]
    predicate: str = "1=1"
    status_field: str | None = None


ASSETS = (
    ("code", "Código", "a.codigo"), ("asset", "Equipo", "a.descripcion"),
    ("category", "Categoría", "a.categoria"), ("quantity", "Unidades", "a.cantidad"),
    ("condition", "Condición", "a.estado"), ("status", "Disponibilidad", "a.disponibilidad"),
    ("area", "Ubicación registrada", "a.ubicacion"), ("person", "Responsable registrado", "a.responsable"),
    ("date", "Fecha de registro", "a.fecha_registro"),
)
ASSIGNMENTS = (
    ("code", "Asignación", "s.codigo"), ("asset_code", "Código activo", "a.codigo"),
    ("asset", "Equipo", "a.descripcion"), ("person", "Responsable", "s.responsable"),
    ("area", "Área", "s.ubicacion"), ("quantity", "Unidades", "s.cantidad"),
    ("status", "Estado", "s.estado"), ("date", "Asignado el", "s.fecha_asignacion"),
    ("closed", "Cierre", "s.fecha_cierre"),
)
LOANS = (
    ("code", "Préstamo", "l.codigo"), ("asset_code", "Código activo", "a.codigo"),
    ("asset", "Equipo", "a.descripcion"), ("person", "Responsable", "l.responsable"),
    ("quantity", "Unidades", "l.cantidad"), ("status", "Estado al corte",
     "CASE WHEN l.estado<>'Entregado' AND l.fecha_vencimiento<:cutoff THEN 'Vencido' ELSE l.estado END"),
    ("date", "Préstamo desde", "l.fecha_prestamo"), ("due", "Vencimiento", "l.fecha_vencimiento"),
    ("returned", "Devolución", "l.fecha_devolucion"),
)
SOURCES = {
    "inventory": Source("Informe de inventario", "Inventario", ASSETS, "assets a", "a.fecha_registro",
                        ("a.codigo",), ("a.descripcion", "a.ubicacion", "a.responsable", "a.categoria"), status_field="a.disponibilidad"),
    "entries": Source("Informe de entradas", "Inventario", ASSETS, "assets a", "a.fecha_registro",
                      ("a.codigo",), ("a.descripcion", "a.categoria")),
    "retirements": Source("Informe de bajas", "Historial",
        (("code","Código activo","e.entity_code_snapshot"), ("asset","Equipo","a.descripcion"),
         ("date","Fecha de baja","e.effective_on"), ("quantity","Unidades retiradas","-e.quantity_delta"),
         ("reason","Causa","e.reason_code"), ("details","Detalle","e.reason_text")),
        "history_events e JOIN assets a ON a.id=e.asset_id", "e.effective_on",
        ("a.codigo",), ("a.descripcion","e.reason_code"),
        "e.event_type IN ('asset.retired_partial','asset.retired_total')"),
    "assignments": Source("Informe de asignaciones", "Asignaciones", ASSIGNMENTS,
        "assignments s JOIN assets a ON a.id=s.asset_id", "s.fecha_asignacion",
        ("s.codigo","a.codigo"), ("a.descripcion","s.responsable","s.ubicacion"), status_field="s.estado"),
    "assignment_returns": Source("Informe de devoluciones de asignaciones", "Asignaciones", ASSIGNMENTS,
        "assignments s JOIN assets a ON a.id=s.asset_id", "s.fecha_cierre",
        ("s.codigo","a.codigo"), ("a.descripcion","s.responsable","s.ubicacion"), "s.estado='Devuelta'"),
    "loans": Source("Informe de préstamos", "Préstamos", LOANS,
        "loans l JOIN assets a ON a.id=l.asset_id", "l.fecha_prestamo",
        ("l.codigo","a.codigo"), ("a.descripcion","l.responsable"), status_field=dict((key, col) for key,_,col in LOANS)["status"]),
    "loan_returns": Source("Informe de devoluciones de préstamos", "Préstamos", LOANS,
        "loans l JOIN assets a ON a.id=l.asset_id", "l.fecha_devolucion",
        ("l.codigo","a.codigo"), ("a.descripcion","l.responsable"), "l.estado='Entregado'"),
    "overdue": Source("Informe de préstamos vencidos", "Préstamos", LOANS + (
        ("delay","Días de atraso","CAST(julianday(:cutoff)-julianday(l.fecha_vencimiento) AS INTEGER)"),),
        "loans l JOIN assets a ON a.id=l.asset_id", "l.fecha_vencimiento",
        ("l.codigo","a.codigo"), ("a.descripcion","l.responsable"),
        "l.estado IN ('Activo','Vencido') AND l.fecha_devolucion IS NULL AND l.fecha_vencimiento<:cutoff"),
    "due": Source("Informe de préstamos por vencer", "Préstamos", LOANS,
        "loans l JOIN assets a ON a.id=l.asset_id", "l.fecha_vencimiento",
        ("l.codigo","a.codigo"), ("a.descripcion","l.responsable"),
        "l.estado IN ('Activo','Vencido') AND l.fecha_devolucion IS NULL"),
}


class SQLiteConversationReportRepository:
    MAX_ROWS = 1000

    def __init__(self, path: Path):
        self.path = path

    def collect(self, plan, cutoff):
        source = SOURCES[plan.source]
        where = [source.predicate]
        params = {"cutoff": cutoff, "limit": self.MAX_ROWS + 1}
        for key, operator, value in (("start", ">=", plan.start), ("end", "<=", plan.end)):
            if value:
                where.append(source.date_field + operator + ":" + key)
                params[key] = value
        if plan.code:
            where.append("(" + " OR ".join(column + "=:code" for column in source.code_fields) + ")")
            params["code"] = plan.code
        if plan.search:
            where.append("(" + " OR ".join(f"instr(lower({column}), lower(:search))>0" for column in source.search_fields) + ")")
            params["search"] = plan.search
        if plan.state:
            where.append(source.status_field + "=:state")
            params["state"] = plan.state
        fields = ", ".join(expression for _, _, expression in source.fields)
        sql = f"SELECT {fields} FROM {source.table} WHERE {' AND '.join(where)} ORDER BY {source.date_field} DESC LIMIT :limit"
        with connection(self.path, readonly=True) as db:
            rows = db.execute(sql, params).fetchall()
        if len(rows) > self.MAX_ROWS:
            raise ValueError("La consulta supera 1.000 registros. Indica un período o un filtro más específico.")
        keys = tuple(key for key, _, _ in source.fields)
        return tuple(dict(zip(keys, row)) for row in rows)
