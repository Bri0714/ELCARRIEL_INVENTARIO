"""Consulta y construcción de 25 filas Flet con volumen; solo bases sintéticas."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import time
import tracemalloc

from controllers.history_controller import HistoryController
from history_models import HistoryFilter, HistoryEvent, OperationContext
from repositories.history_connection import connection, transaction
from migrations.history_v1 import migrate
from services.history_browse_service import HistoryBrowseService
from services.history_service import HistoryWriter
from tests.benchmark_history import measure
from tests.test_history import QA_ACTOR, create_business_fixture, create_asset
from tests.test_asset_history import FakePage
from views.history_view import HistoryView


def run(output):
    results=[]
    with tempfile.TemporaryDirectory(prefix='history_browse_benchmark_') as temporary:
        path=Path(temporary)/'qa.db'
        create_business_fixture(path)
        with transaction(path) as db:
            migrate(db)
            assets=[create_asset(db,f'QA-BROWSE-{index:03d}') for index in range(100)]
        writer=HistoryWriter()
        service=HistoryBrowseService(path)
        view=HistoryView(FakePage(),HistoryController(service))
        count=0
        for target in (1000,10000,100000):
            started=time.perf_counter()
            with connection(path) as db:
                db.execute('PRAGMA cache_size=-65536')
                while count<target:
                    db.execute('BEGIN IMMEDIATE')
                    for _ in range(min(1000,target-count)):
                        identifier=assets[count%len(assets)]
                        before=dict(db.execute('SELECT id,codigo,cantidad,descripcion FROM assets WHERE id=?',(identifier,)).fetchone())
                        after=dict(before,descripcion=f'Descripción QA {count}')
                        db.execute('UPDATE assets SET descripcion=? WHERE id=?',(after['descripcion'],identifier))
                        writer.append(db,OperationContext.create(QA_ACTOR,'asset.edit',{'sequence':count}),
                            [HistoryEvent('asset.edited','asset',identifier,before['codigo'],after,before,reason_text='Medición QA')])
                        count+=1
                    db.commit()
                    if count%10000==0:
                        print(f'Preparados {count} eventos',flush=True)
            preparation=round(time.perf_counter()-started,3)
            now=datetime.now(timezone.utc)
            filters={
                'first_page':HistoryFilter(), 'deep_cursor':HistoryFilter(before_event_id=100),
                'asset_code':HistoryFilter(code='QA-BROWSE-000'),
                'module_action':HistoryFilter(module='inventario',event_type='asset.edited'),
                'operator':HistoryFilter(actor_id=QA_ACTOR.identifier),
                'date_range':HistoryFilter(from_utc=now-timedelta(days=1),until_utc=now+timedelta(days=1)),
                'empty_code':HistoryFilter(code='NO-EXISTE'),
            }
            metrics={label:measure(lambda f=f:service.list_events(f)) for label,f in filters.items()}
            event_id=service.list_events().items[0]['event_id']
            metrics['detail']=measure(lambda:service.get_event(event_id))
            view.items=service.list_events().items
            metrics['build_25_flet_rows']=measure(view._render)
            tracemalloc.start()
            service.list_events(); view._render()
            _,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
            with connection(path,readonly=True) as db:
                assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                assert not db.execute('PRAGMA foreign_key_check').fetchall()
                assert db.execute('SELECT COUNT(*) FROM history_events').fetchone()[0]==target
            record=dict(events=target,preparation_seconds=preparation,measurements=metrics,python_peak_bytes=peak)
            results.append(record)
            print(json.dumps(record),flush=True)
    Path(output).write_text(json.dumps(results,indent=2),encoding='utf-8')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    run(args.output)
