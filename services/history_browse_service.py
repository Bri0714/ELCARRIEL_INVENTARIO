"""Consulta para la pantalla: página pequeña, referencias actuales y solo lectura."""

from dataclasses import replace

from history_errors import HistoryValidationError
from history_models import HistoryFilter, HistoryPage
from repositories.history_connection import connection
from services.history_service import HistoryQueryService


class HistoryBrowseService(HistoryQueryService):
    """Extiende la consulta existente sin modificar eventos ni módulos de negocio."""

    @staticmethod
    def _references(db, items):
        identifiers = sorted({item['asset_id'] for item in items} | {
            item['before']['asset_id'] for item in items if (item.get('before') or {}).get('asset_id')})
        if not identifiers:
            return ()
        placeholders = ','.join('?' for _ in identifiers)
        assets = {row['id']: row for row in db.execute(
            f'SELECT id,codigo,descripcion FROM assets WHERE id IN ({placeholders})', identifiers)}
        return tuple(dict(item, asset_code=assets[item['asset_id']]['codigo'] if item['asset_id'] in assets else '',
                          asset_description=assets[item['asset_id']]['descripcion'] if item['asset_id'] in assets else '')
                     for item in items)

    def list_events(self, filters=HistoryFilter()):
        if not isinstance(filters, HistoryFilter):
            raise HistoryValidationError('Indica filtros de historial válidos.')
        filters.validate()
        with connection(self.database_path, readonly=True) as db:
            db.execute('BEGIN')
            if filters.code:
                asset = db.execute('SELECT id FROM assets WHERE codigo=?', (filters.code,)).fetchone()
                if asset is not None:
                    if filters.asset_id is not None and filters.asset_id != asset['id']:
                        return HistoryPage((), None)
                    filters = replace(filters, code=None, asset_id=asset['id'])
            page = self.repository.list_events(db, filters)
            return HistoryPage(self._references(db, page.items), page.next_before_id)

    def get_event(self, event_id):
        with connection(self.database_path, readonly=True) as db:
            db.execute('BEGIN')
            event = self.repository.get_event(db, event_id)
            if event is None:
                return None
            result = self._references(db, (event,))[0]
            prior_id = (event['before'] or {}).get('asset_id')
            if prior_id is not None:
                prior = db.execute('SELECT codigo,descripcion FROM assets WHERE id=?', (prior_id,)).fetchone()
                result['previous_asset_code'] = prior['codigo'] if prior else ''
                result['previous_asset_description'] = prior['descripcion'] if prior else ''
            return result
