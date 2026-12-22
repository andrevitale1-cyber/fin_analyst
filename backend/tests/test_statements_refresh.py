from datetime import datetime, timezone

import statements_refresh as job


class Cursor:
    def __init__(self, db):
        self.db = db
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def execute(self, sql, args=None):
        self.db.sql.append(sql)
        self.result = (self.db.locked,) if 'advisory' in sql else (self.db.outdated,) if 'EXISTS' in sql else (self.db.last,)
    def fetchone(self):
        return self.result


class Db:
    def __init__(self, locked=True, last=None, outdated=False):
        self.locked, self.last, self.outdated, self.sql, self.closed = locked, last, outdated, [], False
    def cursor(self):
        return Cursor(self)
    def commit(self):
        pass
    def close(self):
        self.closed = True


def test_due_at_night_once_a_day_or_when_stale(monkeypatch):
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'RULES_CHANGED_AT', '2026-12-01T00:00:00+00:00')
    night = datetime(2026, 12, 18, 6, 30, tzinfo=timezone.utc)  # 3:30 in Brasília
    assert job.due(None, night)
    assert job.due(datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc), night)  # yesterday's night
    assert not job.due(datetime(2026, 12, 18, 5, 10, tzinfo=timezone.utc), night)  # already ran tonight
    afternoon = datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc)
    assert not job.due(datetime(2026, 12, 18, 5, 10, tzinfo=timezone.utc), afternoon)
    assert job.due(datetime(2026, 12, 17, 5, 10, tzinfo=timezone.utc), afternoon + (afternoon - afternoon))  # 36 hours: stale


def test_refresh_keeps_every_ticker_of_each_company(monkeypatch):
    import cvm_fundamentals
    db = Db()
    monkeypatch.setattr(job, 'listed', lambda: {'84429695000111': ['WEGE3'], '60872504000123': ['ITUB3', 'ITUB4']})
    monkeypatch.setattr(cvm_fundamentals, 'read_all', lambda cnpjs: (
        {'annual': {'84429695000111': ['a'], '60872504000123': ['b']}, 'quarterly': {'84429695000111': ['q']}},
        {'annual': True, 'quarterly': False}))
    saved = []
    monkeypatch.setattr(cvm_fundamentals, 'save', lambda entries, conn: saved.extend(entries) or True)
    assert job.refresh_once(lambda: db) == 4
    # Each kind keeps its own completeness: a quarterly archive missing never marks the years incomplete.
    assert sorted(saved) == [('ITUB3', 'annual', ['b'], True), ('ITUB4', 'annual', ['b'], True),
                             ('WEGE3', 'annual', ['a'], True), ('WEGE3', 'quarterly', ['q'], False)]
    assert db.closed and any('b3_statements_runs' in sql and 'INSERT' in sql for sql in db.sql)


def test_a_failed_read_still_counts_as_tonights_run(monkeypatch):
    import cvm_fundamentals
    db = Db()
    monkeypatch.setattr(job, 'listed', lambda: {'84429695000111': ['WEGE3']})
    monkeypatch.setattr(cvm_fundamentals, 'read_all', lambda cnpjs: (_ for _ in ()).throw(RuntimeError('CVM down')))
    try:
        job.refresh_once(lambda: db)
    except RuntimeError:
        pass
    assert any('b3_statements_runs' in sql and 'INSERT' in sql for sql in db.sql)  # no new read every half hour
    assert 'SELECT ran_at FROM b3_statements_runs' in ' '.join(db.sql)


def test_another_server_already_refreshing(monkeypatch):
    db = Db(locked=False)
    monkeypatch.setattr(job, 'listed', lambda: (_ for _ in ()).throw(AssertionError('must not read CVM')))
    assert job.refresh_once(lambda: db) == 0 and db.closed


def test_not_due_reads_nothing(monkeypatch):
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'RULES_CHANGED_AT', '2026-01-01T00:00:00+00:00')
    db = Db(last=datetime.now(timezone.utc))
    monkeypatch.setattr(job, 'listed', lambda: (_ for _ in ()).throw(AssertionError('must not read CVM')))
    assert job.refresh_once(lambda: db, now=datetime.now(timezone.utc)) == 0


def test_only_traded_shares_with_a_cnpj(monkeypatch):
    import cvm_registry
    monkeypatch.setattr(cvm_registry, '_year_index', lambda y: {
        'WEGE3': {'cnpj': '84.429.695/0001-11'}, 'WEGE11': {'cnpj': '84.429.695/0001-11'},
        'WEGEA1': {'cnpj': '84.429.695/0001-11'}, 'XPTO3': {'cnpj': ''}})
    monkeypatch.setattr(job, 'CODES', {'09346601000125': ('B3SA3',)})
    assert job.listed() == {'84429695000111': ['WEGE3', 'WEGE11'], '09346601000125': ['B3SA3']}


def test_a_change_in_the_reading_rules_reads_again_at_once(monkeypatch):
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'RULES_CHANGED_AT', '2026-12-17T13:40:00+00:00')
    afternoon = datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc)
    assert job.due(datetime(2026, 12, 17, 13, 26, tzinfo=timezone.utc), afternoon)
    assert not job.due(datetime(2026, 12, 17, 13, 50, tzinfo=timezone.utc), afternoon)


def test_rows_kept_under_older_rules_read_again_at_once(monkeypatch):
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'RULES_CHANGED_AT', '2026-01-01T00:00:00+00:00')
    now = datetime.now(timezone.utc)
    assert job.due(now, now, outdated=True)
    db = Db(last=now, outdated=True)  # a server running older code saved rows after tonight's run
    monkeypatch.setattr(job, 'listed', lambda: {})
    job.refresh_once(lambda: db, now=now)
    assert any('EXISTS' in sql and "'rules'" in sql for sql in db.sql)


def test_only_rows_kept_after_the_last_read_set_off_another():
    import cvm_fundamentals
    seen = []
    class Cur:
        def execute(self, sql, args):
            seen.append((sql, args))
        def fetchone(self):
            return (False,)
    when = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
    assert cvm_fundamentals.outdated(Cur(), when) is False
    sql, args = seen[0]
    assert 'refreshed_at > %s' in sql and args == (when, cvm_fundamentals.RULES_CHANGED_AT)


def test_rows_under_older_rules_are_always_replaced():
    import cvm_fundamentals
    db = Db()
    calls = []
    class Cur(Cursor):
        def execute(self, sql, args=None):
            calls.append((sql, args))
    db.cursor = lambda: Cur(db)
    assert cvm_fundamentals.save([('WEGE3', 'annual', [], False)], db)
    sql, args = calls[0]
    assert "NOT (jsonb_array_length(b3_statements.rows) = 0 OR b3_statements.rows->0->>'rules' = %s)" in sql
    assert args[-1] == cvm_fundamentals.RULES_CHANGED_AT and sql.count('%s') == len(args)
