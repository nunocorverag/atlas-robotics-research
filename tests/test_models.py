"""Hosted model requests stay offline and never require real credentials."""
import io
import json
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from atlas import models
from atlas.models import RUNTIME, ResearchBackend, gemini
from atlas.access import AccessBudget
from atlas.schemas import obj
from atlas.store import connect

TEXT_SCHEMA = obj({'text': {'type': 'string'}})


def response(text, finish='STOP'):
    return io.StringIO(json.dumps({'candidates': [{'finishReason': finish,
                           'content': {'parts': [{'text': text}]}}]}))


def test_gemini_text_request_headers_model_and_timeout():
    with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key', 'GEMINI_MODEL': 'test-flash'}, clear=True), \
            patch('atlas.models.urlopen', return_value=response('Hola')) as send:
        assert gemini('Pregunta', timeout=7) == 'Hola'
    request = send.call_args.args[0]
    assert request.full_url == 'https://generativelanguage.googleapis.com/v1beta/models/test-flash:generateContent'
    assert request.get_header('X-goog-api-key') == 'test-key'
    assert 'test-key' not in request.full_url
    assert send.call_args.kwargs['timeout'] == 7
    payload = json.loads(request.data)
    assert payload['contents'][0]['parts'] == [{'text': 'Pregunta'}]
    assert 'responseMimeType' not in payload['generationConfig']


def test_gemini_structured_request_converts_schema_and_validates():
    schema = obj({'text': {'type': ['string', 'null']}})
    with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key'}, clear=True), \
            patch('atlas.models.urlopen', return_value=response('{"text":null}')) as send:
        assert ResearchBackend('gemini').run('Pregunta', schema, writing=True) == {'text': None}
    payload = json.loads(send.call_args.args[0].data)
    config = payload['generationConfig']
    assert config['responseMimeType'] == 'application/json'
    assert config['responseSchema']['properties']['text'] == {'type': 'string', 'nullable': True}
    assert 'gemini-flash-latest:generateContent' in send.call_args.args[0].full_url


def test_gemini_unsupported_schema_uses_prompt_and_json_mime():
    schema = obj({'text': {'anyOf': [{'type': 'string'}, {'type': 'null'}]}})
    with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key'}, clear=True), \
            patch('atlas.models.urlopen', return_value=response('{"text":"ok"}')) as send:
        assert gemini('Pregunta', schema) == {'text': 'ok'}
    payload = json.loads(send.call_args.args[0].data)
    assert payload['generationConfig']['responseMimeType'] == 'application/json'
    assert 'responseSchema' not in payload['generationConfig']
    assert json.dumps(schema) in payload['contents'][0]['parts'][0]['text']


def test_gemini_rejected_transport_schema_retries_without_it():
    error = HTTPError('https://example.com', 400, 'bad schema', {}, None)
    with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key'}, clear=True), \
            patch('atlas.models.urlopen', side_effect=[error, response('{"text":"ok"}')]) as send:
        assert gemini('Pregunta', TEXT_SCHEMA) == {'text': 'ok'}
    assert send.call_count == 2
    assert 'responseSchema' in json.loads(send.call_args_list[0].args[0].data)['generationConfig']
    assert 'responseSchema' not in json.loads(send.call_args_list[1].args[0].data)['generationConfig']


def test_gemini_rejects_invalid_shape_truncation_and_blocked_response():
    invalid = [response('{"wrong":"field"}'), response('{"text":4}'),
               response('{"text":"ok","extra":1}'), response('not JSON'),
               response('{"text":"ok"}', 'MAX_TOKENS'), io.StringIO('{"candidates":[]}')]
    for result in invalid:
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key'}, clear=True), \
                patch('atlas.models.urlopen', return_value=result):
            try:
                gemini('Pregunta', TEXT_SCHEMA)
            except ValueError:
                pass
            else:
                raise AssertionError('Invalid Gemini response accepted')


def test_gemini_local_validation_checks_union_enum_and_array_bounds():
    schema = obj({'items': {'type': 'array', 'minItems': 1, 'maxItems': 2,
                           'items': {'type': ['integer', 'null'], 'enum': [1, None]}}})
    for data in ({'items': []}, {'items': [True]}, {'items': [2]}, {'items': [1, 1, 1]}):
        try:
            models._validate_json(data, schema)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid JSON accepted')
    models._validate_json({'items': [1, None]}, schema)


def test_gemini_missing_key_is_short_and_never_calls_network():
    with patch.dict('os.environ', {}, clear=True), patch('atlas.models.urlopen') as send:
        try:
            gemini('Pregunta')
        except RuntimeError as exc:
            assert str(exc) == models.MODEL_UNAVAILABLE
        else:
            raise AssertionError('Missing key accepted')
        send.assert_not_called()


def test_gemini_http_errors_are_sanitized_and_not_retried():
    for code in (401, 429, 500):
        error = HTTPError('https://example.com', code, 'test-secret', {}, None)
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'test-secret'}, clear=True), \
                patch('atlas.models.urlopen', side_effect=error) as send:
            try:
                gemini('Pregunta', TEXT_SCHEMA)
            except RuntimeError as exc:
                assert str(exc) == f'Gemini API HTTP {code}'
                assert 'test-secret' not in str(exc)
            else:
                raise AssertionError('HTTP error ignored')
            assert send.call_count == 1


def test_code_secret_default_routing_and_budget_include_retries():
    with TemporaryDirectory() as temporary:
        _check_retry_budget(Path(temporary) / 'usage.db')


def _check_retry_budget(path):
    budget = AccessBudget('fake', {'fake': {'name': 'Example', 'max_calls': 2}}, path=path)
    token = RUNTIME.set({'key': 'session-secret', 'default': 'gemini', 'budget': budget})
    try:
        with patch.dict('os.environ', {}, clear=True), \
                patch('atlas.models.urlopen', side_effect=[
                    HTTPError('https://example.com', 400, 'bad schema', {}, None),
                    response('{"text":"ok"}')]) as send:
            assert gemini('Pregunta', TEXT_SCHEMA) == {'text': 'ok'}
            assert budget.remaining == 0
            assert send.call_args.args[0].get_header('X-goog-api-key') == 'session-secret'
            try:
                models.answer('Otra pregunta')
            except RuntimeError as exc:
                assert 'agotado' in str(exc)
            else:
                raise AssertionError('Code budget exceeded')
            assert send.call_count == 2
    finally:
        RUNTIME.reset(token)


def test_code_budget_is_shared_with_worker_context_and_survives_restart():
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / 'usage.db'
        codes = {'fake': {'name': 'Example', 'max_calls': 1}}
        budget = AccessBudget('fake', codes, path=path)
        token = RUNTIME.set({'budget': budget})
        try:
            context = copy_context()
            with ThreadPoolExecutor(1) as executor:
                executor.submit(context.run, models.before_call).result()
            assert budget.remaining == 0
            assert AccessBudget('fake', codes, path=path).remaining == 0
        finally:
            RUNTIME.reset(token)


def test_gemini_never_runs_web_research_or_local_file_reading():
    with patch('atlas.models.urlopen') as send, patch('atlas.models.subprocess.run') as run:
        for kwargs in ({}, {'writing': True, 'read_path': '/tmp/example'}):
            try:
                ResearchBackend('gemini').run('Pregunta', TEXT_SCHEMA, **kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError('Local-only operation accepted')
        send.assert_not_called()
        run.assert_not_called()


def test_grounded_ask_gemini_records_backend_without_local_models():
    from atlas.pipeline import ask

    with TemporaryDirectory() as temporary, connect(Path(temporary) / 'atlas.db') as db, \
            patch.dict('os.environ', {'GEMINI_API_KEY': 'test-key'}, clear=True), \
            patch('atlas.models.urlopen', return_value=response('No hay dato en la base.')) as send:
        result = ask(db, 'Pregunta pública', backend='gemini')
        assert result['answer'] == 'No hay dato en la base.'
        assert db.execute('SELECT backend FROM jobs WHERE id=?', (result['job'],)).fetchone()[0] == 'gemini'
        assert send.call_count == 1
