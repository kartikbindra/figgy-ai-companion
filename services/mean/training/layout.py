"""Lay out training text exactly as Ollama sends it to the model."""
import json

from ..prompt import HINTS
from ..tools import TOOLS, intent


def compact(value):
    # Ollama writes tool schemas as compact JSON in this field order.
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def render(messages, tools=None):
    """Lay out a prompt exactly as the installed model's Ollama template does with thinking off."""
    text, last = '', max(i for i, m in enumerate(messages) if m['role'] == 'user')
    for i, message in enumerate(messages):
        role, content = message['role'], message['content']
        if role == 'system':
            text += '<|im_start|>system\n\n' + content
            if tools:
                listed = ''
                for tool in tools:
                    function = tool['function']
                    spec = function['parameters']
                    listed += '\n{"type": "function", "function": ' + compact(
                        {'name': function['name'], 'description': function['description'],
                         'parameters': {k: spec[k] for k in ('type', 'required', 'properties')}}) + '}'
                text += ('\n\n# Tools\n\nYou may call one or more functions to assist with the user query.\n\nYou are provided with function '
                         'signatures within <tools></tools> XML tags:\n<tools>' + listed + '\n</tools>\n\nFor each function call, return a json '
                         'object with function name and arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n'
                         '{"name": <function-name>, "arguments": <args-json-object>}\n</tool_call>')
            text += '<|im_end|>\n'
        elif role == 'user':
            text += '<|im_start|>user\n' + content + (' /no_think' if i == last else '') + '<|im_end|>\n'
        else:
            text += '<|im_start|>assistant\n' + content + '<|im_end|>\n'
    return text + '<|im_start|>assistant\n<think>\n\n</think>\n\n'


def chat(system, history, he, tools=False):
    turns = [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': t} for i, t in enumerate(history)]
    he += HINTS.get(intent(he), '') if tools else ''
    return render([{'role': 'system', 'content': system}, *turns, {'role': 'user', 'content': he}], TOOLS if tools else None)
