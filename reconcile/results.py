import json

from reconcile.book_store import BookStore


def decode_book_result(encoded):
    return json.loads(encoded)


def read_book_result(store: BookStore, session, book_id):
    encoded = store.read_snapshot(session, book_id)
    return decode_book_result(encoded) if encoded is not None else None
