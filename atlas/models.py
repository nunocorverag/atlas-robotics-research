"""Standard-library adapters for hosted Gemini, local Ollama and subscription CLIs."""
from .codes import normalize
import json
import os
import subprocess
from contextvars import ContextVar
from urllib.error import HTTPError
from urllib.parse import quote
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .config import load

RUNTIME = ContextVar('atlas_model_runtime', default=None)

OLLAMA = 'http://127.0.0.1:11434/api/chat'


MODEL_UNAVAILABLE = 'Esta función necesita un modelo; en la versión en línea no está configurado'


def before_call():
    runtime = RUNTIME.get()
    if runtime and runtime.get('budget') is not None:
        runtime['budget'].consume()


def gemini_key():
    runtime = RUNTIME.get() or {}
    return os.environ.get('GEMINI_API_KEY') or runtime.get('key')


def _validate_json(value, schema):
    """Validate the JSON Schema subset used by Atlas without extra dependencies."""
    if 'anyOf' in schema:
        for option in schema['anyOf']:
            try:
                _validate_json(value, option)
                return
            except ValueError:
                pass
        raise ValueError('Gemini JSON union mismatch')
    types = {'object': dict, 'array': list, 'string': str, 'number': (int, float),
             'integer': int, 'boolean': bool, 'null': type(None)}
    expected = schema.get('type')
    if expected:
        choices = expected if isinstance(expected, list) else [expected]
        if not any(isinstance(value, types[t]) and
                   (t not in ('number', 'integer') or not isinstance(value, bool)) for t in choices):
            raise ValueError('Gemini JSON type mismatch')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError('Gemini JSON enum mismatch')
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        if set(schema.get('required', [])) - value.keys():
            raise ValueError('Gemini JSON missing required fields')
        if schema.get('additionalProperties') is False and value.keys() - properties.keys():
            raise ValueError('Gemini JSON unexpected fields')
        for key in value.keys() & properties.keys():
            _validate_json(value[key], properties[key])
    if isinstance(value, list) and 'items' in schema:
        if not schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', float('inf')):
            raise ValueError('Gemini JSON array length mismatch')
        for item in value:
            _validate_json(item, schema['items'])


def _gemini_schema(schema):
    """Convert simple schemas; unsupported unions use prompt plus local validation."""
    result = {}
    for key, value in schema.items():
        if key == 'additionalProperties':
            continue
        if key == 'type' and isinstance(value, list):
            concrete = [t for t in value if t != 'null']
            if len(concrete) != 1:
                raise ValueError('Unsupported union')
            result['type'] = concrete[0]
            result['nullable'] = 'null' in value
        elif key == 'properties':
            result[key] = {k: _gemini_schema(v) for k, v in value.items()}
        elif key == 'items':
            result[key] = _gemini_schema(value)
        elif key in ('type', 'required', 'enum', 'description', 'minItems', 'maxItems'):
            result[key] = value
        else:
            raise ValueError('Unsupported schema keyword')
    return result


def gemini(prompt, schema=None, timeout=180):
    key = gemini_key()
    if not key:
        raise RuntimeError(MODEL_UNAVAILABLE)
    config = {'temperature': 0.2}
    if schema is not None:
        config['responseMimeType'] = 'application/json'
        try:
            config['responseSchema'] = _gemini_schema(schema)
        except ValueError:
            prompt += '\nReturn JSON matching this schema:\n' + json.dumps(schema)
    model = quote(os.environ.get('GEMINI_MODEL', 'gemini-flash-latest'), safe='-._')
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    def send():
        before_call()
        payload = {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
                   'generationConfig': config}
        request = Request(url, data=json.dumps(payload).encode(),
                          headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            # Never expose server response bodies or credentials in UI or job logs.
            raise RuntimeError(f'Gemini API HTTP {exc.code}') from None
    try:
        data = send()
    except RuntimeError as exc:
        if str(exc) != 'Gemini API HTTP 400' or 'responseSchema' not in config:
            raise
        config.pop('responseSchema')
        prompt += '\nReturn JSON matching this schema:\n' + json.dumps(schema)
        data = send()
    candidates = data.get('candidates') or []
    if not candidates or candidates[0].get('finishReason') not in (None, 'STOP'):
        raise ValueError('Gemini returned no complete answer')
    text = ''.join(p.get('text', '') for p in candidates[0].get('content', {}).get('parts', [])
                   if not p.get('thought')).strip()
    if not text:
        raise ValueError('Gemini returned no text')
    if schema is None:
        return text
    value = normalize(json.loads(text))
    _validate_json(value, schema)
    return value


def answer(prompt, timeout=180):
    """Answer from stored evidence using the UI default or local Ollama."""
    if (RUNTIME.get() or {}).get('default') == 'gemini':
        return gemini(prompt, timeout=timeout)
    default = (RUNTIME.get() or {}).get('default')
    if default and default != 'ollama':
        return ResearchBackend(default).run(prompt, {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}, writing=True)['text']
    before_call()
    model = load()['models']['basic']
    payload = {'model': model, 'messages': [{'role': 'user', 'content': prompt}], 'stream': False, 'think': False,
               'options': {'temperature': 0.2, 'num_ctx': 16384}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    return data['message']['content'].strip()


def classify(prompt):
    """Classify with the configured UI model or local Ollama."""
    if (RUNTIME.get() or {}).get('default') not in (None, 'ollama'):
        return answer(prompt)
    before_call()
    payload = {'model': load()['models']['basic'], 'messages': [{'role': 'user', 'content': prompt}],
               'stream': False, 'think': False, 'options': {'temperature': 0, 'num_ctx': 2048}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=60) as response:
        return json.load(response)['message']['content'].strip()


def structured_local(prompt, schema, timeout=600):
    """Ask Ollama to constrain output to the report schema."""
    before_call()
    payload = {'model': load()['models']['basic'], 'messages': [{'role': 'user', 'content': prompt}],
               'stream': False, 'think': False, 'format': schema,
               'options': {'temperature': 0.2, 'num_ctx': 16384, 'num_predict': 6144}}
    request = Request(OLLAMA, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        return normalize(json.loads(json.load(response)['message']['content']))


def _extract_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0]
    start = min([i for i in (text.find('{'), text.find('[')) if i >= 0], default=0)
    return normalize(json.JSONDecoder().raw_decode(text[start:])[0])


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
        if self.name == 'gemini':
            if not writing or read_path:
                raise ValueError('Web research and file reading require local CLI tools')
            return gemini(prompt, schema, self.timeout)
        before_call()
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
