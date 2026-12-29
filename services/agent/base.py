"""What every tool of a job is made of."""
from dataclasses import dataclass


class Refused(ValueError):
    """The tool did nothing. The message tells the model what to do instead.

    `final` ends the job, and he hears the message. `unsure` means that something may have been saved after all.
    """

    def __init__(self, message, *, final=False, unsure=False):
        super().__init__(message)
        self.final, self.unsure = final, unsure


@dataclass
class Done:
    """`text` is for the model. `receipt` is the sentence he hears, and only a real change has one."""
    text: str
    receipt: str = ''
    kind: str = ''


@dataclass
class Ask:
    """A step that waits for his yes. `run` does it, and only the app can call it."""
    question: str
    run: object


def spec(name, about, required=(), /, **fields):
    return {'type': 'function', 'function': {'name': name, 'description': about, 'parameters': {
        'type': 'object', 'properties': {key: {'type': 'string', 'description': text} for key, text in fields.items()}, 'required': list(required)}}}
