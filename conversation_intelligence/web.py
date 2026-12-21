import json
from urllib.parse import urlparse, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .core import Store


def serve(path, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed(self):
            hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
            return self.headers.get('Host') in hosts and self.headers.get('Origin', f'http://127.0.0.1:{port}') in {'http://' + h for h in hosts}

        def respond(self, status, data, kind='application/json'):
            self.send_response(status)
            self.send_header('Content-Type', kind + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data if isinstance(data, bytes) else json.dumps(data).encode())

        def do_GET(self):
            if not self.allowed():
                return self.respond(403, {'error': 'Local access required'})
            if self.path == '/':
                return self.respond(200, Path(__file__).with_name('index.html').read_bytes(), 'text/html')
            if self.path in ('/app.js', '/app.css'):
                return self.respond(200, Path(__file__).with_name(self.path[1:]).read_bytes(), 'text/javascript' if self.path.endswith('.js') else 'text/css')
            route = urlparse(self.path)
            if route.path in ('/api/conversations', '/api/detail', '/api/groups'):
                store = Store(path)
                try:
                    query = parse_qs(route.query)
                    if route.path == '/api/detail':
                        revision = query.get('id', [''])[0]
                        if not revision:
                            raise ValueError('Revision is required')
                        rows = store.rows(revision)
                        if not rows:
                            return self.respond(404, {'error': 'Not found'})
                        detail = rows[0]
                        detail['history'] = store.history(revision)
                        return self.respond(200, detail)
                    rows = store.rows()
                    search = query.get('q', [''])[0].lower()
                    rows = [r for r in rows if search in json.dumps([r['metadata'],r['body'],r['run']],ensure_ascii=False).lower()]
                    if route.path == '/api/groups':
                        mode = query.get('view', ['Themes'])[0]
                        groups = {}
                        for row in rows:
                            meta = row['metadata']
                            observations = row['run']['observations'] if row['run'] and row['run']['status']=='completed' else []
                            observations = [o for o in observations if o.get('review')!='rejected']
                            if mode == 'Themes':
                                keys = [(o['kind']+' / '+o['category'], o['kind']+' / '+o['category']) for o in observations]
                            else:
                                field = 'prospect' if mode=='Prospects' else 'rep'
                                label = meta.get(field) or 'Unlinked · '+meta['external_id']
                                identity = meta.get('rep_id') if mode == 'Coaching' else meta.get('prospect')
                                keys = [(json.dumps([meta['source'],meta['account'],identity or label]), label)]
                            for key,label in keys:
                                group = groups.setdefault(key, {'label':label, 'calls':set(), 'assets':{}})
                                group['calls'].add(row['conversation_id'])
                                selected = [o for o in observations if (mode != 'Coaching' or o['kind'] == 'coaching') and (mode != 'Themes' or o['kind'] + ' / ' + o['category'] == key)]
                                group['assets'][row['id']] = {'id':row['id'],'title':meta['title'],'date':meta['date'],'observations':selected}
                        data = [{'label':g['label'],'calls':len(g['calls']),'assets':sorted(g['assets'].values(),key=lambda r:str(r['date']))} for g in groups.values()]
                        return self.respond(200,data)
                    page = max(0,int(query.get('page',['0'])[0]))
                    summary=[]
                    for row in rows[page*30:page*30+30]:
                        summary.append({'id':row['id'],'conversation_id':row['conversation_id'],'metadata':row['metadata'],'status':row['run']['status'] if row['run'] else 'Awaiting analysis'})
                    return self.respond(200,{'items':summary,'total':len(rows),'calls':len({r['conversation_id'] for r in rows}),'analyzed':sum(bool(r['run'] and r['run']['status']=='completed') for r in rows),'page':page})
                except ValueError:
                    return self.respond(400,{'error':'Invalid query'})
                finally:
                    store.db.close()
            self.respond(404, {'error': 'Not found'})

        def do_POST(self):
            if not self.allowed() or self.headers.get('Content-Type') != 'application/json':
                return self.respond(403, {'error': 'Local JSON request required'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length < 10000:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(length), parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
                if not isinstance(data, dict):
                    raise ValueError('Expected object')
                store = Store(path)
                try:
                    if self.path == '/api/review':
                        store.review(data['run'], data['index'], data['decision'])
                    elif self.path == '/api/roles':
                        store.roles(data['conversation'], data['roles'])
                    else:
                        return self.respond(404, {'error': 'Not found'})
                finally:
                    store.db.close()
                self.respond(200, {'ok': True})
            except (ValueError, KeyError, TypeError):
                self.respond(400, {'error': 'Invalid request'})
    print(f'Open http://127.0.0.1:{port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
