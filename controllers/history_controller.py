"""Casos de consulta de Historial; independiente de Flet y sin escrituras."""

from datetime import date, datetime, time, timedelta, timezone

from history_errors import HistoryValidationError
from history_models import HistoryFilter


COLOMBIA = timezone(timedelta(hours=-5), 'Colombia')


class HistoryController:
    def __init__(self, service):
        self.service = service

    @staticmethod
    def filters(*, module='', event_type='', code='', actor='', start='', end='',
                asset_id=None, operation_id=None):
        def clean(value):
            if value is None:
                return None
            if not isinstance(value, str):
                raise HistoryValidationError('Revisa los textos de los filtros.')
            return value.strip() or None

        def day(value, label):
            value = clean(value)
            if value is None:
                return None
            try:
                result = date.fromisoformat(value)
                if result.isoformat() != value:
                    raise ValueError
                return result
            except ValueError:
                raise HistoryValidationError(f'{label}: escribe una fecha válida en formato AAAA-MM-DD.') from None

        first, last = day(start, 'Desde'), day(end, 'Hasta')
        if first and last and first > last:
            raise HistoryValidationError('La fecha Desde debe ser anterior o igual a Hasta.')
        try:
            lower = datetime.combine(first, time.min, COLOMBIA) if first else None
            upper = datetime.combine(last+timedelta(days=1), time.min, COLOMBIA) if last else None
        except OverflowError:
            raise HistoryValidationError('La fecha Hasta está fuera del rango admitido.') from None
        code = clean(code)
        result = HistoryFilter(module=clean(module), event_type=clean(event_type),
            code=code.upper() if code else None, actor_id=clean(actor), from_utc=lower, until_utc=upper,
            asset_id=asset_id, operation_id=operation_id, limit=25)
        result.validate()
        return result

    def list_events(self, filters):
        return self.service.list_events(filters)

    def get_event(self, event_id):
        event = self.service.get_event(event_id)
        if event is None:
            raise HistoryValidationError('No se encontró el evento. Actualiza el Historial y vuelve a intentar.')
        return event
