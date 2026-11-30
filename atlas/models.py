"""Model adapters. No API keys: local Ollama plus the subscription CLIs already logged in on this machine."""
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .config import load

OLLAMA = 'http://127.0.0.1:11434/api/chat'


def answer(prompt, timeout=180):
    """Basic model: local Ollama, thinking off. Used for answers and summaries from facts already in the base."""
    model = load()['models']['basic']
    payload = {'model': model, 'messages': [{'role': 'user', 'content': prompt}], 'stream': False, 'think': False,
               'options': {'temperature': 0.2, 'num_ctx': 16384}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    return data['message']['content'].strip()


def classify(prompt):
    """Deterministic local classification without external services."""
    payload = {'model': load()['models']['basic'], 'messages': [{'role': 'user', 'content': prompt}],
               'stream': False, 'think': False, 'options': {'temperature': 0, 'num_ctx': 2048}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=60) as response:
        return json.load(response)['message']['content'].strip()


def structured_local(prompt, schema, timeout=600):
    """Ask Ollama to constrain output to the report schema."""
    payload = {'model': load()['models']['basic'], 'messages': [{'role': 'user', 'content': prompt}],
               'stream': False, 'think': False, 'format': schema,
               'options': {'temperature': 0.2, 'num_ctx': 16384, 'num_predict': 6144}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(json.load(response)['message']['content'])


def _extract_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0]
    start = min([i for i in (text.find('{'), text.find('[')) if i >= 0], default=0)
    return json.JSONDecoder().raw_decode(text[start:])[0]


class ResearchBackend:
    """Advanced model with web access, reached through its official CLI."""

    def __init__(self, name='claude', timeout=600, models=None):
        self.name, self.timeout = name, timeout
        self.models = models or load()['models']

    def command(self, prompt, schema, schema_path, out, writing=False):
        if self.name == 'claude':
            if writing:
                # Structured output guarantees the JSON shape; prose answers made the analysis writer fail.
                return ['claude', '-p', prompt, '--model', self.models.get('claude', 'sonnet'), '--output-format', 'json',
                        '--allowedTools', '', '--json-schema', json.dumps(schema), '--no-session-persistence']
            return ['claude', '-p', prompt, '--model', self.models.get('claude', 'sonnet'), '--output-format', 'json',
                    '--allowedTools', '' if writing else 'WebSearch,WebFetch', '--json-schema', json.dumps(schema),
                    '--no-session-persistence']
        if self.name == 'codex':
            return ['codex', 'exec', '--model', self.models.get('codex', 'gpt-5.6-terra'), '--output-schema',
                    str(schema_path), '-o', str(out), '--sandbox', 'read-only', '--skip-git-repo-check', prompt]
        if self.name == 'agy':
            return ['agy', '-p', prompt + '\nResponde solo con el JSON.', '--model',
                    self.models.get('agy', 'gemini-3.8-flash-high'), '--output-format', 'json', '--mode', 'plan',
                    '--json-schema', json.dumps(schema)]
        raise ValueError(f'Unknown backend: {self.name}')

    def run(self, prompt, schema, writing=False, read_path=None):
        with TemporaryDirectory() as tmp:
            out, schema_path = Path(tmp) / 'output.json', Path(tmp) / 'schema.json'
            schema_path.write_text(json.dumps(schema))
            env = {k: v for k, v in os.environ.items() if k not in ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT')}
            command = self.command(prompt, schema, schema_path, out, writing)
            if read_path:
                if self.name != 'claude':
                    raise ValueError('File reading requires Claude')
                command[command.index('--allowedTools') + 1] = f'Read(/{Path(read_path).resolve()})'
                command += ['--add-dir', str(Path(read_path).resolve().parent)]
            result = subprocess.run(command, capture_output=True, text=True,
                                    timeout=self.timeout, env=env, cwd=tmp)
            if result.returncode != 0:
                raise RuntimeError(f'{self.name} exited {result.returncode}: {(result.stderr or result.stdout)[-400:]}')
            raw = out.read_text() if self.name == 'codex' else result.stdout
            data = _extract_json(raw)
            if isinstance(data, dict) and self.name == 'claude' and isinstance(data.get('structured_output'), dict):
                return data['structured_output']  # the CLI envelope; the answer itself may have a "text" key
            if isinstance(data, dict) and not writing:
                for key in ('structured_output', 'result', 'response', 'text'):
                    if data.get(key):
                        data = data[key]
                        break
            return _extract_json(data) if isinstance(data, str) else data
