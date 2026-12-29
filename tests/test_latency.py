"""Latency measurement: the stored turn timings and the benchmark's arithmetic."""
import argparse
import io
import time
import wave

from fastapi.testclient import TestClient
import pytest

from scripts import bench_latency as bench
from scripts.figgy_desktop import create_app
from services.inference.runtime import GenerationResult


ORIGIN = 'http://127.0.0.1:8798'


def finished(client, text):
    identifier = client.post('/api/chat', json={'text': text}).json()['id']
    for _ in range(200):
        snapshot = client.get('/api/chat/' + identifier).json()
        if snapshot['status'] != 'running':
            return snapshot
        time.sleep(.02)
    raise AssertionError('The reply did not finish.')


def test_turn_metrics_record_the_whole_answer_time_and_attempts(tmp_path, monkeypatch):
    def answer(runtime, text, turns, memories, cancel, emit, *, tools, options):
        emit('Bold of you.')
        return 'Bold of you.', [], GenerationResult(3, .5, 'stop', first_token_seconds=.2), {'attempts': 2}

    app = create_app(tmp_path, ORIGIN, '')
    monkeypatch.setattr('scripts.figgy_desktop.qwen.answer', answer)
    monkeypatch.setattr(app.state.desktop, 'local_profile', lambda _runtime: {})
    metrics = finished(TestClient(app, base_url=ORIGIN), 'I bought another notebook.')['metrics']
    assert metrics['attempts'] == 2
    assert metrics['first_token_seconds'] == .2
    assert metrics['answer_seconds'] >= 0


def test_renderer_timings_merge_into_the_stored_turn(tmp_path):
    client = TestClient(create_app(tmp_path, ORIGIN, ''), base_url=ORIGIN)
    turn = finished(client, 'I want to kill myself')  # The fixed crisis reply needs no model.
    path = f'/api/chat/{turn["id"]}/timings'
    assert client.post(path, json={'reply_seconds': 1.5, 'first_audio_seconds': 2}).status_code == 204
    for stored in (client.get('/api/chat/' + turn['id']).json(), client.get('/api/bootstrap').json()['turns'][-1]):
        assert stored['metrics'] == {**turn['metrics'], 'reply_seconds': 1.5, 'first_audio_seconds': 2}
        assert stored['outputs'] == turn['outputs']
    assert client.post('/api/chat/unknown/timings', json={'reply_seconds': 1}).status_code == 404


@pytest.mark.parametrize('body', ['{}', '{"tokens": 1}', '{"reply_seconds": -1}', '{"reply_seconds": 601}',
                                  '{"reply_seconds": "1"}', '{"reply_seconds": true}', '{"reply_seconds": NaN}',
                                  '{"reply_seconds": Infinity}', '{"reply_seconds": 1, "speech_seconds": null}'])
def test_renderer_timings_are_validated(tmp_path, body):
    client = TestClient(create_app(tmp_path, ORIGIN, ''), base_url=ORIGIN)
    turn = finished(client, 'I want to kill myself')
    response = client.post(f'/api/chat/{turn["id"]}/timings', content=body,
                           headers={'Content-Type': 'application/json'})
    assert response.status_code == 400
    assert client.get('/api/chat/' + turn['id']).json()['metrics'] == turn['metrics']


def test_benchmark_percentiles_and_totals():
    assert bench.percentile([4, 1, 3, 2], .5) == 2.5
    assert bench.percentile([7], .9) == 7
    assert bench.percentile(range(11), .9) == 9
    row = bench.add_totals({'stt': 1, 'model_total': 2, 'model_first_sentence': 1, 'tts': 3, 'tts_first_sentence': .5}, .5, bench.STAGES)
    assert (row['total'], row['total_first_sentence']) == (6.5, 3)
    # A tool call has no speech, and a partial run has no honest total.
    assert 'total' not in bench.add_totals({'stt': 1, 'model_total': 2}, .5, bench.STAGES)
    assert 'total' not in bench.add_totals({'model_total': 2, 'tts': 3}, .5, ('model', 'tts'))
    summary = bench.summarize([{'stt': 1}, {'stt': 3}, {'error': 'x'}])
    assert summary == {'stt': {'median': 2, 'p90': 2.8, 'samples': 2}}


def test_benchmark_inputs():
    assert len(set(bench.MESSAGES)) == 20
    assert bench.first_sentence('That is a choice. Another one.') == 'That is a choice.'
    # Too short to be spoken alone.
    assert bench.first_sentence('Oh. That is a choice. Another one.') == 'Oh. That is a choice.'
    assert bench.silence_setting(bench.ROOT) > 0
    assert bench.stage_list('stt, tts') == ('stt', 'tts')
    with pytest.raises(argparse.ArgumentTypeError):
        bench.stage_list('stt,speech')
    source = io.BytesIO()
    with wave.open(source, 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(24000)
        output.writeframes(b'\x00\x10' * 24000)
    # One second becomes 16,000 samples, plus the quiet lead and tail.
    assert len(bench.to_clip(source.getvalue())) == 2 * (16000 + int(.28 * 16000) + int(.5 * 16000))
