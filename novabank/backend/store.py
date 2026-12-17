"""Application storage. SQLite for local runs. Swap for DynamoDB in a hosted deployment."""
import json
import sqlite3
import threading
import time
import uuid


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.execute("""CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, customer_name TEXT, status TEXT NOT NULL,
            created REAL NOT NULL, application TEXT NOT NULL, result TEXT, review TEXT, replies TEXT)""")
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(applications)").fetchall()]
        if "replies" not in cols:  # a database made by version 1
            self.db.execute("ALTER TABLE applications ADD COLUMN replies TEXT")
        self.db.commit()

    @staticmethod
    def _row(r):
        if r is None:
            return None
        d = dict(r)
        for k in ("application", "result", "review"):
            d[k] = json.loads(d[k]) if d[k] else None
        d["replies"] = json.loads(d["replies"]) if d.get("replies") else []
        return d

    def create(self, customer, application) -> str:
        app_id = "A-" + uuid.uuid4().hex[:8].upper()
        with self.lock:
            self.db.execute("INSERT INTO applications VALUES (?,?,?,?,?,?,NULL,NULL,NULL)",
                            (app_id, customer["id"], customer["name"], "PROCESSING", time.time(),
                             json.dumps(application)))
            self.db.commit()
        return app_id

    def set_result(self, app_id, status, result):
        with self.lock:
            self.db.execute("UPDATE applications SET status=?, result=? WHERE id=?",
                            (status, json.dumps(result), app_id))
            self.db.commit()

    def get(self, app_id):
        with self.lock:
            return self._row(self.db.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone())

    def list(self, customer_id=None, status=None):
        q, args = "SELECT * FROM applications WHERE 1=1", []
        if customer_id:
            q += " AND customer_id=?"; args.append(customer_id)
        if status:
            q += " AND status=?"; args.append(status)
        with self.lock:
            return [self._row(r) for r in self.db.execute(q + " ORDER BY created DESC", args).fetchall()]

    def review(self, app_id, reviewer, decision, note):
        """Only an application waiting for review can be reviewed, and only once."""
        with self.lock:
            cur = self.db.execute("UPDATE applications SET status=?, review=? WHERE id=? AND status='PENDING_REVIEW'",
                                  (decision, json.dumps({"by": reviewer, "decision": decision, "note": note,
                                                         "at": time.time()}), app_id))
            self.db.commit()
            return cur.rowcount == 1

    def add_reply(self, app_id, customer_id, text):
        """The customer answers a 'more information needed' request. The application goes back to review."""
        with self.lock:
            row = self.db.execute("SELECT replies FROM applications WHERE id=? AND customer_id=? AND status='RETURNED'",
                                  (app_id, customer_id)).fetchone()
            if row is None:
                return False
            replies = json.loads(row[0]) if row[0] else []
            replies.append({"text": text, "at": time.time()})
            self.db.execute("UPDATE applications SET status='PENDING_REVIEW', replies=? WHERE id=?",
                            (json.dumps(replies), app_id))
            self.db.commit()
            return True

    def count_recent(self, customer_id, window_s):
        with self.lock:
            r = self.db.execute("SELECT COUNT(*) FROM applications WHERE customer_id=? AND created>?",
                                (customer_id, time.time() - window_s)).fetchone()
            return r[0]
