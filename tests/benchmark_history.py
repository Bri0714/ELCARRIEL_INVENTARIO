"""Volumen creciente, consulta paginada y coste incremental de escritura en copia QA."""

from dataclasses import replace
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import statistics
import tempfile
import time
import tracemalloc

from history_models import Actor, OperationContext, HistoryEvent, HistoryFilter
from history_errors import (HistoryValidationError, HistoryConflictError, HistoryStorageError,
                            HistoryBusyError, HistorySchemaError)
from services.history_actor_service import WindowsActorProvider
from services.history_service import HistoryWriter, HistoryQueryService
from repositories.sqlite_history_repository import SQLiteHistoryRepository
from repositories.history_connection import connection, transaction
from migrations.history_v1 import migrate, verify_schema
from tests.test_history import QA_ACTOR, create_business_fixture, create_asset


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = 40


def summarize(values):
    ordered = sorted(values)
    return {"samples": len(values), "median_ms": round(statistics.median(values), 3),
            "p95_ms": round(ordered[math.ceil(len(values) * .95) - 1], 3),
            "max_ms": round(max(values), 3)}


def measure(callback):
    for _ in range(3): callback()
    values = []
    for _ in range(SAMPLES):
        start = time.perf_counter(); callback(); values.append((time.perf_counter() - start) * 1000)
    return summarize(values)


def run(output_path=None):
    results = []
    with tempfile.TemporaryDirectory(prefix="history_benchmark_", dir=tempfile.gettempdir()) as temporary:
        assert Path(temporary).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        path = Path(temporary) / "benchmark.db"
        create_business_fixture(path)
        writer = HistoryWriter()
        query = HistoryQueryService(path)
        with transaction(path) as db:
            migrate(db)
            asset_ids = [create_asset(db, f"QA-BENCH-{number:03d}") for number in range(100)]
        sequence = 0

        def edit(db, use_history=True):
            nonlocal sequence
            sequence += 1
            asset_id = asset_ids[sequence % len(asset_ids)]
            before = dict(db.execute("SELECT id,codigo,cantidad,descripcion FROM assets WHERE id=?", (asset_id,)).fetchone())
            after = {**before, "descripcion": f"Medición QA {sequence}"}
            db.execute("UPDATE assets SET descripcion=? WHERE id=?", (after["descripcion"], asset_id))
            if use_history:
                context = OperationContext.create(QA_ACTOR, "asset.edit", {"qa_sequence": sequence})
                event = HistoryEvent("asset.edited", "asset", asset_id, before["codigo"], after, before, reason_text="Medición sintética")
                return writer.append(db, context, [event])

        for target in (1000, 10000, 100000):
            with connection(path, readonly=True) as db:
                count = db.execute("SELECT COUNT(*) FROM history_events").fetchone()[0]
            load_start = time.perf_counter()
            # Preparación masiva: una conexión reutilizada; mediciones posteriores usan conexiones nuevas.
            with connection(path) as db:
                db.execute("PRAGMA cache_size=-65536")
                while count < target:
                    batch = min(1000, target - count)
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        for _ in range(batch): edit(db)
                        db.commit()
                    except BaseException:
                        db.rollback()
                        raise
                    previous = count
                    count += batch
                    if count // 10000 != previous // 10000 or count == target:
                        print(f"Volumen preparado: {count} eventos", flush=True)
            load_seconds = round(time.perf_counter() - load_start, 3)
            now = datetime.now(timezone.utc)
            cases = {
                "page_25": HistoryFilter(), "page_100": HistoryFilter(limit=100),
                "asset_page_25": HistoryFilter(asset_id=asset_ids[0]),
                "code_page_25": HistoryFilter(code="QA-BENCH-000"),
                "module_page_25": HistoryFilter(module="inventario"),
                "action_page_25": HistoryFilter(event_type="asset.edited"),
                "actor_page_25": HistoryFilter(actor_id=QA_ACTOR.identifier),
                "date_page_25": HistoryFilter(from_utc=now-timedelta(days=1), until_utc=now+timedelta(days=1)),
                "empty_code": HistoryFilter(code="NO-EXISTE"),
                "empty_actor": HistoryFilter(actor_id="NO-EXISTE"),
                "empty_dates": HistoryFilter(until_utc=now-timedelta(days=1)),
                "deep_cursor": HistoryFilter(before_event_id=100),
            }
            metrics = {name: measure(lambda f=filters: query.list_events(f)) for name, filters in cases.items()}
            def single_write(use_history):
                with transaction(path) as db: edit(db, use_history)
            writing = {False: [], True: []}
            for i in range(SAMPLES + 3):
                for use_history in ((False, True) if i % 2 else (True, False)):
                    start = time.perf_counter(); single_write(use_history); elapsed = (time.perf_counter() - start) * 1000
                    if i >= 3: writing[use_history].append(elapsed)
            metrics["write_business_only"] = summarize(writing[False])
            metrics["write_business_and_history"] = summarize(writing[True])
            tracemalloc.start()
            for _ in range(10): query.list_events()
            _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
            with connection(path, readonly=True) as db:
                plans = {
                    "asset": [tuple(row) for row in db.execute("EXPLAIN QUERY PLAN SELECT event_id FROM history_events WHERE asset_id=? ORDER BY event_id DESC LIMIT ?", (asset_ids[0], 26))],
                    "cursor": [tuple(row) for row in db.execute("EXPLAIN QUERY PLAN SELECT event_id FROM history_events WHERE event_id<? ORDER BY event_id DESC LIMIT ?", (100, 26))],
                }
                assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                assert not db.execute("PRAGMA foreign_key_check").fetchall()
            results.append({"events_at_query_measurement": target, "load_seconds_since_previous_volume": load_seconds,
                            "database_megabytes": round(path.stat().st_size / 1024**2, 3),
                            "page_25_python_peak_bytes": peak, "metrics": metrics, "query_plans": plans})
            print(json.dumps({"events": target, "page_25": metrics["page_25"], "write_with_history": metrics["write_business_and_history"]}), flush=True)
    report = {"at_utc": datetime.now(timezone.utc).isoformat(), "scope": "Datos sintéticos en copia local; núcleo sin Flet ni módulos conectados.",
              "p95_method": "nearest rank ceil(n*0.95)-1", "volumes": results}
    if output_path is not None:
        Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    run(parser.parse_args().output)
