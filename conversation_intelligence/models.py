import json
import os
import hashlib
import importlib.metadata
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request


def parse(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0].strip()
    return json.loads(text)


class MLX:
    def __init__(self, path):
        path = Path(path).expanduser().resolve()
        if not path.is_dir() or not (path / 'config.json').is_file():
            raise ValueError('Provide a downloaded local MLX model directory')
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
        from mlx_lm import load
        self.model, self.tokenizer = load(str(path), tokenizer_config={'trust_remote_code': False})
        files = sorted(path.glob('*.safetensors')) + sorted(path.glob('*.json')) + sorted(path.glob('*.jinja'))
        if not any(f.suffix == '.safetensors' for f in files):
            raise ValueError('Local model weights are missing')
        fingerprint = hashlib.sha256()
        for file in files:
            fingerprint.update(file.name.encode())
            with file.open('rb') as stream:
                for block in iter(lambda: stream.read(1024*1024), b''):
                    fingerprint.update(block)
        self.identity = 'mlx:' + fingerprint.hexdigest() + ':' + importlib.metadata.version('mlx-lm') + ':temp0:max1800'

    def generate(self, prompt):
        from mlx_lm import generate
        from mlx_lm.sample_utils import make_sampler
        tokens = self.tokenizer.apply_chat_template([{'role': 'user', 'content': prompt}], add_generation_prompt=True)
        return parse(generate(self.model, self.tokenizer, prompt=tokens, max_tokens=1800, sampler=make_sampler(temp=0), verbose=False))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Model redirects are forbidden')


class Ollama:
    def __init__(self, model, url='http://127.0.0.1:11434'):
        parsed = urlparse(url)
        if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', '::1') or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
            raise ValueError('Ollama must use a loopback IP with no credentials or URL path')
        if 'cloud' in model.lower():
            raise ValueError('Cloud models are forbidden')
        self.url, self.model = url.rstrip('/'), model
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(self.url + '/api/tags', timeout=10) as response:
            installed = json.load(response).get('models', [])
        match = next((m for m in installed if m.get('name') in (model,model+':latest')), None)
        if not match or not match.get('digest'):
            raise ValueError('Model must already be installed locally; disable Ollama cloud with OLLAMA_NO_CLOUD=1')
        with opener.open(Request(self.url + '/api/show', data=json.dumps({'model': model}).encode(), headers={'Content-Type':'application/json'}), timeout=10) as response:
            info = json.load(response)
        if info.get('remote_model') or info.get('remote_host') or info.get('details',{}).get('format') != 'gguf' or not info.get('model_info'):
            raise ValueError('Only verified local GGUF Ollama models are supported')
        self.identity = 'ollama:' + match['digest'] + ':temp0'

    def generate(self, prompt):
        data = json.dumps({'model': self.model, 'prompt': prompt, 'stream': False, 'format': 'json', 'options': {'temperature': 0}}).encode()
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(Request(self.url + '/api/generate', data=data, headers={'Content-Type': 'application/json'}), timeout=600) as response:
            return parse(json.load(response)['response'])
