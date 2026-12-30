import json
import sqlite3
from pathlib import Path
from datetime import datetime

SCHEMA = '''
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  title TEXT NOT NULL,
  kind TEXT NOT NULL,
  mode TEXT NOT NULL,
  validation TEXT NOT NULL,
  output_dir TEXT NOT NULL,
  state TEXT NOT NULL,
  metadata TEXT NOT NULL
);
'''

class JobStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as c:
            c.executescript(SCHEMA)

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def save(self, plan, out_dir: Path, state: str = 'GENERATED'):
        with self._connect() as c:
            c.execute('INSERT INTO jobs (created_at,title,kind,mode,validation,output_dir,state,metadata) VALUES (?,?,?,?,?,?,?,?)',
                      (datetime.now().isoformat(timespec='seconds'), plan.topic.title,
                       plan.topic.kind, 'DEMO' if plan.topic.demo else 'MANUAL',
                       plan.status, str(out_dir), state, json.dumps(plan.to_dict(), ensure_ascii=False)))

    def history(self, limit=20):
        with self._connect() as c:
            return c.execute('SELECT created_at,title,validation,output_dir,state FROM jobs ORDER BY id DESC LIMIT ?', (limit,)).fetchall()

    def save_carousel(self, topic, out_dir: Path, state: str | None = None):
        """Record carousel in existing jobs schema; no migration of old rows."""
        folder=Path(out_dir)
        data=json.loads((folder/'carousel_metadata.json').read_text(encoding='utf-8'))
        validation=data['validation']
        state=state or data['review_state']
        if state not in ('DEMO','REVIEW_REQUIRED'):
            raise ValueError('미검증 캐러셀은 게시 완료로 기록할 수 없습니다.')
        with self._connect() as c:
            c.execute('INSERT INTO jobs (created_at,title,kind,mode,validation,output_dir,state,metadata) VALUES (?,?,?,?,?,?,?,?)',
                      (datetime.now().isoformat(timespec='seconds'), topic.title, topic.kind,
                       'CAROUSEL_'+str(data['options']['count']), validation, str(folder), state,
                       json.dumps(data,ensure_ascii=False)))
