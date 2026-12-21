import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .core import worker_lock
from .labels import Classifier, LabelStore, MODEL


def make_server(path, port=8765, classifier=None):
    manager = classifier or Classifier(path)
    store = LabelStore(path)
    try:
        store.refresh_index()
        try:
            with worker_lock(store.path), store.db:
                store.db.execute("UPDATE label_results SET status='failed',error='Interrupted before completion. Retry this call.' WHERE status='running'")
        except ValueError:
            pass
    finally:
        store.close()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed(self):
            actual_port = self.server.server_address[1]
            hosts = {f'127.0.0.1:{actual_port}', f'localhost:{actual_port}'}
            return self.headers.get('Host') in hosts and self.headers.get('Origin', f'http://127.0.0.1:{actual_port}') in {'http://' + host for host in hosts}

        def respond(self, status, data, kind='application/json'):
            payload = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', kind + '; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if not self.allowed():
                return self.respond(403, {'error': 'Local access required.'})
            route = urlparse(self.path)
            assets = {'/': ('label_index.html', 'text/html'), '/labels.js': ('labels.js', 'text/javascript'), '/labels.css': ('labels.css', 'text/css')}
            if route.path in assets:
                file, content_type = assets[route.path]
                return self.respond(200, Path(__file__).with_name(file).read_bytes(), content_type)
            if route.path == '/favicon.ico':
                return self.respond(204, b'', 'image/x-icon')
            store = LabelStore(path)
            try:
                query = {key: values[0] for key, values in parse_qs(route.query).items()}
                if route.path == '/api/status':
                    return self.respond(200, {'stats': store.stats(), 'job': dict(manager.progress), 'has_key': bool(manager.key()), 'model': MODEL, 'labels': store.labels()})
                if route.path == '/api/calls':
                    page = int(query.get('page', 0))
                    if not 0 <= page <= 100000:
                        raise ValueError('Invalid page.')
                    return self.respond(200, store.calls(query.get('q', '')[:300], query.get('label', ''), query.get('value', 'present'), query.get('status', ''), page))
                if route.path == '/api/call':
                    return self.respond(200, store.detail(query.get('id', '')))
                if route.path == '/api/insights':
                    return self.respond(200, {'labels': store.insights(), 'stats': store.stats()})
                return self.respond(404, {'error': 'Not found.'})
            except ValueError as error:
                return self.respond(400, {'error': str(error)})
            finally:
                store.close()

        def do_POST(self):
            if not self.allowed() or self.headers.get('Content-Type') != 'application/json':
                return self.respond(403, {'error': 'Local JSON request required.'})
            store = None
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= 25_000_000:
                    raise ValueError('Upload one transcript file at a time, up to 20 MB.')
                def invalid_constant(value):
                    raise ValueError('Invalid JSON number.')
                data = json.loads(self.rfile.read(length), parse_constant=invalid_constant)
                if not isinstance(data, dict):
                    raise ValueError('Invalid request.')
                if self.path == '/api/key':
                    with manager.lock:
                        if manager.progress['running']:
                            raise ValueError('Stop classification before changing the API key.')
                        manager.save_key(data.get('key'))
                    return self.respond(200, {'ok': True})
                if self.path == '/api/classify':
                    if type(data.get('retry', False)) is not bool:
                        raise ValueError('Invalid retry option.')
                    return self.respond(200, manager.start(data.get('retry', False)))
                if self.path == '/api/stop':
                    manager.stop_event.set()
                    return self.respond(200, {'ok': True})
                store = LabelStore(path)
                if self.path == '/api/upload':
                    return self.respond(200, store.upload(data.get('name'), data.get('text')))
                if self.path == '/api/labels':
                    with manager.lock:
                        if manager.progress['running']:
                            raise ValueError('Stop classification before editing labels.')
                        store.save_labels(data.get('labels'))
                    return self.respond(200, {'ok': True})
                return self.respond(404, {'error': 'Not found.'})
            except (ValueError, KeyError, TypeError) as error:
                return self.respond(400, {'error': str(error) if isinstance(error, ValueError) else 'Invalid request.'})
            finally:
                if store:
                    store.close()

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.classifier = manager
    return server


def serve(path, port):
    server = make_server(path, port)
    print(f'Open http://127.0.0.1:{server.server_address[1]}', flush=True)
    try:
        server.serve_forever()
    finally:
        server.classifier.stop_event.set()
        server.server_close()
