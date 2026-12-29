import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from time import monotonic


logger = logging.getLogger(__name__)


class QueryRejected(RuntimeError):
    pass


@dataclass(frozen=True)
class Policy:
    tables: Mapping[str, frozenset[str]]
    max_rows: int = 100
    max_steps: int = 100_000
    timeout_seconds: float = 2.0

    def __post_init__(self):
        if not self.tables or min(self.max_rows, self.max_steps, self.timeout_seconds) <= 0:
            raise ValueError('Invalid policy')
        if any(not cols or not table for table, cols in self.tables.items()):
            raise ValueError('Explicit table and column permissions are required')


@dataclass(frozen=True)
class Result:
    route: str
    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    truncated: bool


FUNCTIONS = frozenset({'count', 'sum', 'avg', 'min', 'max', 'round', 'lower',
                       'upper', 'length', 'coalesce', 'abs', 'like'})


class ReadOnlyExecutor:
    def __init__(self, path: str | Path, policy: Policy):
        self.uri = Path(path).resolve().as_uri() + '?mode=ro'
        self.policy = Policy({k: frozenset(v) for k, v in policy.tables.items()},
                             policy.max_rows, policy.max_steps, policy.timeout_seconds)

    def _connect(self):
        db = sqlite3.connect(self.uri, uri=True, timeout=self.policy.timeout_seconds)
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 16_000)
        return db

    def _catalog(self, db):
        ordinary = {r[1] for r in db.execute('PRAGMA main.table_list')
                    if r[0] == 'main' and r[2] == 'table' and not r[1].startswith('sqlite_')}
        catalog = {}
        for table, allowed in self.policy.tables.items():
            if table not in ordinary:
                raise QueryRejected('Policy requires ordinary database tables')
            columns = {r[0] for r in db.execute(
                'SELECT name FROM pragma_table_xinfo(?) WHERE hidden = 0', (table,))}
            if not allowed <= columns:
                raise QueryRejected('Policy columns do not match schema')
            catalog[table] = sorted(allowed)
        return catalog

    def schema(self):
        db = self._connect()
        try:
            return self._catalog(db)
        finally:
            db.close()

    def execute(self, sql: str, route: str = 'direct', params: tuple = ()) -> Result:
        if not isinstance(sql, str) or len(sql) > 16_000 or not re.match(r'^\s*SELECT\b', sql, re.I):
            raise QueryRejected('Only bounded SELECT statements are accepted')
        db = self._connect()
        try:
            catalog = self._catalog(db)

            def authorize(action, first, second, database, source):
                if source is not None:
                    return sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_SELECT:
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_READ and first in catalog:
                    if database == 'main' and second in catalog[first]:
                        return sqlite3.SQLITE_OK
                    if database in ('main', None) and second == '':
                        return sqlite3.SQLITE_OK  # COUNT(*) table-level read.
                if action == sqlite3.SQLITE_FUNCTION and second and second.lower() in FUNCTIONS:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            deadline = monotonic() + self.policy.timeout_seconds
            steps = 0
            interval = min(100, self.policy.max_steps)

            def progress():
                nonlocal steps
                steps += interval
                return int(steps >= self.policy.max_steps or monotonic() >= deadline)

            db.set_authorizer(authorize)
            db.set_progress_handler(progress, interval)
            cursor = db.execute(sql, params)
            rows = cursor.fetchmany(self.policy.max_rows + 1)
            logger.info("query_completed", extra={"route": route, "row_count": min(len(rows), self.policy.max_rows)})
            return Result(route, tuple(c[0] for c in cursor.description),
                          tuple(rows[:self.policy.max_rows]), len(rows) > self.policy.max_rows)
        except sqlite3.Error:
            logger.info("query_rejected", extra={"route": route})
            raise QueryRejected('Query denied, invalid or resource limit reached') from None
        finally:
            db.close()


class Service:
    def __init__(self, executor: ReadOnlyExecutor, templates: Mapping[str, str],
                 generate: Callable[[str, dict], str] | None = None):
        self.executor = executor
        self.templates = dict(templates)
        self.generate = generate

    def template(self, question: str):
        if not isinstance(question, str) or not question.strip() or len(question) > 4000:
            raise QueryRejected('Invalid question')
        return self.templates.get(' '.join(question.lower().split()))

    def generated_sql(self, question: str):
        if self.generate is None:
            raise QueryRejected('No matching template or SQL generator')
        return self.generate(question, self.executor.schema())

    def ask(self, question: str) -> Result:
        sql = self.template(question)
        if sql is not None:
            return self.executor.execute(sql, 'deterministic')
        return self.executor.execute(self.generated_sql(question), 'generated')
