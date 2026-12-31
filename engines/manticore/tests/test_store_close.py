"""Store.close_local：只关本线程的只读连接，不动别的线程（HTTP 每个请求一个线程，请求末尾调用）。不需要 Manticore。"""
import sqlite3
import threading

from guji_manticore.store import Store


def _store(tmp_path):
    p = tmp_path / 'store.sqlite'
    c = sqlite3.connect(p)
    c.executescript("CREATE TABLE meta(k TEXT, v TEXT); CREATE TABLE books(book TEXT, no INTEGER);"
                    "INSERT INTO meta VALUES('passages','0'); INSERT INTO books VALUES('b1',1);")
    c.commit()
    c.close()
    return Store(p)


def test_close_local_only_this_thread(tmp_path):
    s = _store(tmp_path)
    opened, release, done, result = threading.Event(), threading.Event(), threading.Event(), {}

    def other():                       # 另一个「请求线程」：持有连接，等主线程关完自己的再用
        result['conn'] = s.db
        opened.set()
        release.wait(5)
        try:
            result['rows'] = list(s.db.execute('SELECT k FROM meta'))
        except Exception as e:  # noqa: BLE001
            result['err'] = e
        done.set()

    t = threading.Thread(target=other)
    t.start()
    assert opened.wait(5)
    mine = s.db
    assert mine is not result['conn']
    s.close_local()
    assert getattr(s.local, 'db', None) is None
    release.set()
    assert done.wait(5)
    t.join()
    assert 'err' not in result and result['rows'] == [('passages',)]   # 别的线程的连接没被关
    s.close_local()                                                   # 重复调用无害
    assert s.db is not mine and list(s.db.execute('SELECT 1')) == [(1,)]   # 关后再用会重开
