"""The blind sheet must hide which version wrote a reply, and the counts must read raw replies as the app does."""
from services.comic import humor_compare as compare


def version(epoch, joke):
    lines = [{'kind': 'roast', 'history': [], 'he': f'line {n}', 'note': None, 'replies': [f'{joke} {n}', f'{joke} again {n}']} for n in range(6)]
    return {'epoch': epoch, 'held-out loss': {}, 'replies': lines + [{'kind': 'serious', 'history': [], 'he': 'x', 'note': 'sad', 'replies': ['I am sorry.']}],
            'tools': {'four minutes': '<tool_call>\n{"name": "timer", "arguments": {"action": "start"}}\n</tool_call>', 'hello': 'Hi.'}}


def test_sheet_mixes_versions_and_leaves_sad_lines_out():
    rows = compare.sheet([version(0, 'old'), version(1, 'mid'), version(2, 'new')], '2')
    assert len(rows) == 24 and {epoch for epoch, _, _ in rows} == {'0', '2'} and all(reply.startswith('old' if epoch == '0' else 'new') for epoch, _, reply in rows)
    assert len({tuple(epoch for epoch, at, _ in rows if at == line) for line in range(6)}) > 1  # not always in the same order


def test_tool_calls_and_facts_are_counted():
    assert compare.tool_call('<tool_call>\n{"name": "timer", "arguments": {"action": "start"}}\n</tool_call>')['name'] == 'timer'
    assert compare.tool_call('<tool_call>\n{"name": "rocket", "arguments": {}}\n</tool_call>') is None and compare.tool_call('A joke.') is None
    asked = []

    def score(calls, holdout):
        asked.append(calls)
        return [] if holdout else [{'text': 'four minutes', 'expect': {'type': 'timer'}, 'by': 'model', 'ok': True}, {'text': 'hello', 'expect': None, 'by': 'model', 'ok': True}]

    found = compare.facts(version(0, 'you walk like a damn'), {('you', 'walk', 'like', 'a', 'damn')}, score)
    assert set(asked[0]) == {'four minutes'} and found['tool requests'] == found['chat left alone'] == '1/1' and found['version'] == '0'
    assert compare.name({'epoch': 2, 'steered': True}) == '2+push'
    assert found['share 5 words with a training reply'] == '12/12' and found['heat'] == {2: 12}
