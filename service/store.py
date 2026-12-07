"""Short SQLite transactions; callers offload these synchronous methods to threads."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class TaskStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("""CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY, question TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
                created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
                agent_status TEXT, report TEXT, error_code TEXT, error TEXT
            )""")
            connection.execute("""UPDATE tasks SET status='failed', finished_at=?,
                error_code='service_restarted', error='服务重启，未完成任务已终止；请重新创建任务'
                WHERE status IN ('queued','running')""", (utc_now(),))

    def create(self, question):
        task_id = str(uuid4())
        with self.connection() as connection:
            connection.execute("INSERT INTO tasks (task_id,question,status,created_at) VALUES (?,?,'queued',?)",
                               (task_id, question, utc_now()))
        return self.get(task_id)

    def get(self, task_id):
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE task_id=?", (str(task_id),)).fetchone()
        return dict(row) if row else None

    def start(self, task_id):
        with self.connection() as connection:
            connection.execute("UPDATE tasks SET status='running', started_at=? WHERE task_id=? AND status='queued'",
                               (utc_now(), task_id))

    def finish(self, task_id, *, status, report=None, agent_status=None, error_code=None, error=None):
        with self.connection() as connection:
            connection.execute("""UPDATE tasks SET status=?, finished_at=?, report=?,
                agent_status=?, error_code=?, error=? WHERE task_id=? AND status IN ('queued','running')""",
                               (status, utc_now(), report, agent_status, error_code, error, task_id))
