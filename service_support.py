import hashlib
import http.client
import json
import re
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


class PendingResult(Exception):
    def response(self):
        raise NotImplementedError


def identifier(value, field):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value):
        raise Problem(400, 'invalid_' + field)
    return value


def object_value(value, field):
    if not isinstance(value, dict):
        raise Problem(400, 'invalid_' + field)
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def stable_id(prefix, *identity):
    digest = hashlib.sha256(canonical(identity).encode('ascii')).hexdigest()
    return f'{prefix}-{digest}'


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=4)
    db.row_factory = sqlite3.Row
    return db


@contextmanager
def write_transaction(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def loopback_url(value):
    parsed = urlsplit(value)
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.port is None:
        raise ValueError('expected an HTTP URL on 127.0.0.1 with an explicit port')
    if parsed.netloc != f'127.0.0.1:{parsed.port}' or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('expected a service base URL')
    return f'http://127.0.0.1:{parsed.port}'


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port, handler, database, peer=None, station_id=None, stations=None):
        self.database = database
        self.peer = loopback_url(peer) if peer is not None else None
        self.station_id = station_id
        self.stations = {} if stations is None else stations
        super().__init__(('127.0.0.1', port), handler)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server_port}'


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size <= 0:
                raise Problem(400, 'invalid_body')
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise Problem(400, 'invalid_body')
            payload = object_value(json.loads(raw), 'body')
            result = self.dispatch(self.path, payload)
            status, encoded = 200, canonical(result).encode('ascii')
        except PendingResult as pending:
            status, encoded = 202, canonical(pending.response()).encode('ascii')
        except Problem as exc:
            status, encoded = exc.status, canonical({'error': exc.code}).encode('ascii')
        except ValueError:
            status, encoded = 400, b'{"error":"invalid_json"}'
        except sqlite3.OperationalError:
            status, encoded = 503, b'{"error":"database_unavailable"}'
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            pass


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_json(base_url, path, payload):
    if base_url is None:
        raise Problem(503, 'peer_unavailable')
    url = loopback_url(base_url) + path
    request = Request(url, data=canonical(payload).encode('ascii'), headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}), _NoRedirects())
    try:
        with opener.open(request, timeout=4) as response:
            result = json.load(response)
            if not isinstance(result, dict):
                raise Problem(503, 'invalid_peer_response')
            return result
    except HTTPError as exc:
        with exc:
            try:
                error = json.load(exc).get('error', 'peer_request_failed')
            except (ValueError, AttributeError):
                error = 'peer_request_failed'
        if not 400 <= exc.code < 500:
            raise Problem(503, 'peer_unavailable') from exc
        raise Problem(exc.code, error) from exc
    except (URLError, OSError, ValueError, http.client.HTTPException) as exc:
        raise Problem(503, 'peer_unavailable') from exc
