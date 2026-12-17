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
        self.result = (self.db.locked,) if 'advisory' in sql else (self.db.last,)
    def fetchone(self):
        return self.result


class Db:
    def __init__(self, locked=True, last=None):
        self.locked, self.last, self.sql, self.closed = locked, last, [], False
    def cursor(self):
        return Cursor(self)
    def commit(self):
        pass
    def close(self):
        self.closed = True


def test_due_at_night_once_a_day_or_when_stale():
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
        {'annual': {'84429695000111': ['a'], '60872504000123': ['b']}, 'quarterly': {'84429695000111': ['q']}}, True))
    saved = []
    monkeypatch.setattr(cvm_fundamentals, 'save', lambda entries, conn: saved.extend(entries) or True)
    assert job.refresh_once(lambda: db) == 4
    assert sorted(saved) == [('ITUB3', 'annual', ['b'], True), ('ITUB4', 'annual', ['b'], True),
                             ('WEGE3', 'annual', ['a'], True), ('WEGE3', 'quarterly', ['q'], True)]
    assert db.closed


def test_another_server_already_refreshing(monkeypatch):
    db = Db(locked=False)
    monkeypatch.setattr(job, 'listed', lambda: (_ for _ in ()).throw(AssertionError('must not read CVM')))
    assert job.refresh_once(lambda: db) == 0 and db.closed


def test_not_due_reads_nothing(monkeypatch):
    db = Db(last=datetime.now(timezone.utc))
    monkeypatch.setattr(job, 'listed', lambda: (_ for _ in ()).throw(AssertionError('must not read CVM')))
    assert job.refresh_once(lambda: db, now=datetime.now(timezone.utc)) == 0


def test_only_traded_shares_with_a_cnpj(monkeypatch):
    import cvm_registry
    monkeypatch.setattr(cvm_registry, '_year_index', lambda y: {
        'WEGE3': {'cnpj': '84.429.695/0001-11'}, 'WEGE11': {'cnpj': '84.429.695/0001-11'},
        'WEGEA1': {'cnpj': '84.429.695/0001-11'}, 'XPTO3': {'cnpj': ''}})
    assert job.listed() == {'84429695000111': ['WEGE3', 'WEGE11']}
