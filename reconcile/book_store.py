import json

from service_support import Problem, canonical


class BookStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.executescript('''
            CREATE TABLE IF NOT EXISTS received_receipts (
                session TEXT NOT NULL, receipt_id TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY (session, receipt_id)
            );
            CREATE TABLE IF NOT EXISTS book_snapshots (
                session TEXT NOT NULL, book_id TEXT NOT NULL, snapshot TEXT NOT NULL,
                PRIMARY KEY (session, book_id)
            );
        ''')

    def record_receipt(self, session, receipt):
        receipt_id = receipt['receipt_id']
        encoded = canonical(receipt)
        self.db.execute('''INSERT INTO received_receipts VALUES (?, ?, ?)
            ON CONFLICT (session, receipt_id) DO NOTHING''', (session, receipt_id, encoded))
        row = self.db.execute('SELECT receipt FROM received_receipts WHERE session = ? AND receipt_id = ?',
                              (session, receipt_id)).fetchone()
        if row['receipt'] != encoded:
            raise Problem(409, 'receipt_id_conflict')
        return json.loads(row['receipt'])

    def read_session_receipts(self, session):
        rows = self.db.execute('SELECT receipt FROM received_receipts WHERE session = ? ORDER BY receipt_id', (session,))
        return [json.loads(row['receipt']) for row in rows]

    def save_snapshot(self, session, book_id, snapshot):
        self.db.execute('INSERT INTO book_snapshots VALUES (?, ?, ?)', (session, book_id, canonical(snapshot)))

    def read_snapshot(self, session, book_id):
        row = self.db.execute('SELECT snapshot FROM book_snapshots WHERE session = ? AND book_id = ?',
                              (session, book_id)).fetchone()
        return row['snapshot'] if row else None
