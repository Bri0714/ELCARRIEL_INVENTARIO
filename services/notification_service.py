"""Bandeja derivada del estado vigente del préstamo; entrega Windows independiente."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from database import get_connection


@dataclass(frozen=True)
class OverdueNotice:
    loan_id: int
    code: str
    asset: str
    responsible: str
    quantity: int
    due: str


class NotificationRepository(ABC):
    @abstractmethod
    def pending(self): ...


class SqliteNotificationRepository(NotificationRepository):
    def pending(self):
        with get_connection() as db:
            return [OverdueNotice(*r) for r in db.execute("""
                SELECT l.id,l.codigo,a.codigo || ' · ' || a.descripcion,
                       l.responsable,l.cantidad,l.fecha_vencimiento
                FROM loans l JOIN assets a ON a.id=l.asset_id
                WHERE l.estado='Vencido' ORDER BY l.fecha_vencimiento,l.id
            """)]

    def count_pending(self):
        # fix: contador de solo lectura; no cargar préstamos ni reservar escrituras.
        with get_connection() as db:
            return db.execute("""SELECT COUNT(*) FROM loans
                WHERE estado='Vencido' OR (estado='Activo' AND fecha_vencimiento < ?)""",
                (date.today().isoformat(),)).fetchone()[0]

    def claim(self, notice):
        with get_connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS notification_delivery (
                loan_id INTEGER NOT NULL REFERENCES loans(id), due TEXT NOT NULL,
                attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                result TEXT NOT NULL DEFAULT 'Intentando',
                PRIMARY KEY(loan_id,due))''')
            return db.execute("""INSERT INTO notification_delivery(loan_id,due) VALUES (?,?)
                              ON CONFLICT(loan_id,due) DO UPDATE SET result='Intentando',attempted_at=CURRENT_TIMESTAMP
                              WHERE notification_delivery.result='No enviado; consultar bandeja'""",
                              (notice.loan_id,notice.due)).rowcount == 1

    def finish(self, notice, result):
        with get_connection() as db:
            db.execute('UPDATE notification_delivery SET result=? WHERE loan_id=? AND due=?',
                       (result,notice.loan_id,notice.due))


class NotificationService:
    def __init__(self, loans, repository=None, notifier=None):
        self.loans=loans
        self.repository=repository or SqliteNotificationRepository()
        self.notifier=notifier
        self.delivery_issue=False

    def pending(self):
        # Reutilizar la regla existente; no duplicar la transición a Vencido.
        self.loans.listar()
        return self.repository.pending()

    def startup(self):
        import logging
        for notice in self.pending():
            if self.notifier and self.repository.claim(notice):
                try:
                    self.notifier.send(notice)
                    self.repository.finish(notice,'Enviado a Windows')
                except Exception:
                    self.delivery_issue=True
                    logging.exception('No se pudo emitir una notificación de Windows')
                    self.repository.finish(notice,'No enviado; consultar bandeja')
