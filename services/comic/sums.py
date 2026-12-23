"""Work out plain arithmetic in code. The local model gets about half of it wrong."""
import ast
import math
import operator
import re
from fractions import Fraction

UNITS = {word: n for n, word in enumerate(
    'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split())}
UNITS.update({word: n * 10 for n, word in enumerate('twenty thirty forty fifty sixty seventy eighty ninety'.split(), 2)})
SCALES = {'hundred': 100, 'thousand': 1000, 'million': 10 ** 6}
WORD = '(?:' + '|'.join(sorted((*UNITS, *SCALES), key=len, reverse=True)) + ')'
SPOKEN = re.compile(rf'\b{WORD}(?:(?:\s+and\s+|[\s-]+){WORD})*\b')
NUMBER = r'\d+(?:\.\d+)?'
VALUE = rf'-?{NUMBER}'

# "Into" means multiplied by in Indian English.
SYMBOLS = ((r'\b(?:multiplied by|times|into)\b|[×·]|(?<=[\d)])\s*x\s*(?=[\d(])', '*'), (r'\b(?:divided by|over)\b|÷', '/'), (r'\bplus\b', '+'),
           (r'\bminus\b|[−–]', '-'), (r'\b(?:to the power(?: of)?|raised to(?: the power(?: of)?)?)\b|\^', '**'),
           (r'\bsquared\b', '**2'), (r'\bcubed\b', '**3'), (r'\b(?:the )?square root of\s+(' + NUMBER + ')', r'sqrt(\1)'),
           (rf'({NUMBER})\s*(?:%|percent|per cent) of\b', r'(\1/100)*'), (r'\bhalf of\b', '(1/2)*'),
           (rf'\b(?:add|(?:the )?sum of)\s+({VALUE})\s+(?:and|to|with)\s+({VALUE})', r'\1+\2'),
           (rf'\b(?:multiply|(?:the )?product of)\s+({VALUE})\s+(?:by|and|with)\s+({VALUE})', r'\1*\2'),
           (rf'\bdivide\s+({VALUE})\s+by\s+({VALUE})', r'\1/\2'), (rf'\bsubtract\s+({VALUE})\s+from\s+({VALUE})', r'\2-\1'))
LEAD = re.compile(
    r"^(?:(?:hey|ok|okay|yo|so|and|now|figgy|please|quick|quickly|right|wait|um|uh|alright)\b[\s,.!:]*)*"
    r"(?P<ask>(?:(?:can|could|would|will) you\s+|do you know\s+|please\s+)*(?:(?:tell me|calculate|compute|work out|figure out|solve|evaluate|do)\b\s*)?"
    r"(?:(?:what(?:'s|s| is| are| does| do you get (?:if|when) (?:you|i)|)|how much (?:is|does|are))(?=[\s(]))?\s*(?:the answer to\s+)?)")
TAIL = re.compile(r"(?P<ask>(?:\s*(?:=|\?|\b(?:equals?(?: to)?|is|makes?|come to)\b))*)(?:\s*(?:[?.!,]|\b(?:please|then|again|exactly|figgy|for me|bro|man)\b))*$")
CLAIM = re.compile(rf"^(?:(?:is|isn't|does|doesn't)\s+)?(?P<sum>.*[\d)])\s*(?:\s|=|\bis\b|\bequals?\b|\bmakes?\b)\s*(?P<claim>{VALUE})$")
SUM = re.compile(r'(?:sqrt\(|[\d.+\-*/() ])+')
# Dates, scores and names that only look like sums.
NOT_SUMS = re.compile(r'(?:9/11|26/11|24/7|7/11|7/7|50/50|20/20|10/10|\d+/\d+/\d+|(?:19|20)\d\d-\d\d(?:\d\d)?)')
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
LIMIT = 10 ** 15


def spoken_number(match):
    total = current = 0
    for word in re.findall(r'[a-z]+', match[0]):
        if word in UNITS:
            current += UNITS[word]
        elif word == 'hundred':
            current = (current or 1) * 100
        elif word in SCALES:
            total, current = total + (current or 1) * SCALES[word], 0
    return str(total + current)


def work_out(node):
    if isinstance(node, ast.Expression):
        return work_out(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        value = Fraction(str(node.value))
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = work_out(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'sqrt' and len(node.args) == 1:
        inside = work_out(node.args[0])
        root = Fraction(math.isqrt(inside.numerator), math.isqrt(inside.denominator))
        value = root if root * root == inside else Fraction(math.sqrt(inside))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        base, power = work_out(node.left), work_out(node.right)
        if power.denominator != 1 or abs(power) > 64:
            raise ValueError('power out of range')
        value = Fraction(base) ** int(power)
    elif isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
        value = OPERATORS[type(node.op)](work_out(node.left), work_out(node.right))
    else:
        raise ValueError('not a sum')
    if abs(value) > LIMIT:
        raise ValueError('too large')
    return value


def written(value):
    """Return the number as text, and whether it had to be rounded."""
    if value.denominator == 1:
        return f'{int(value):,}', False
    places = 2 if abs(value) >= 1 else 4
    rounded = round(value, places)
    if not rounded:
        return f'{float(value):.3g}', True
    whole, _, rest = f'{float(rounded):,.{places}f}'.partition('.')
    rest = rest.rstrip('0')
    return whole + ('.' + rest if rest else ''), rounded != value


def evaluate(text):
    text = text.strip()
    # A number alone is not a sum.
    if len(text) > 120 or not SUM.fullmatch(text) or not re.search(r'sqrt|[\d)]\s*[+\-*/]', text):
        return None
    return work_out(ast.parse(text, mode='eval'))


def answer(text):
    """Return the opening of the reply, such as "168.", or None when he did not ask for a plain sum."""
    text = SPOKEN.sub(spoken_number, text.strip().lower().replace('’', "'"))
    text = re.sub(r'(?<=\d),(?=\d)', '', text)
    command = re.search(r'\b(?:minus|subtract|divided?)\b', text)
    for pattern, symbol in SYMBOLS:
        text = re.sub(pattern, symbol, text)
    lead = LEAD.match(text)
    body = text[lead.end():]
    tail = TAIL.search(body)
    asked = bool(command or lead['ask'].strip() or tail['ask'].strip())
    body = body[:tail.start()].strip()
    if NOT_SUMS.fullmatch(body) or (not asked and re.fullmatch(r'[\d.]+(?:\s*-\s*|/)[\d.]+', body)):
        return None
    try:
        value = evaluate(body)
        if value is not None:
            number, rounded = written(value)
            return ('About ' if rounded else '') + number + '.'
        claim = CLAIM.match(body)
        value = evaluate(claim['sum']) if claim else None
        if value is None:
            return None
        number, rounded = written(value)
        right = number.replace(',', '') == written(Fraction(claim['claim']))[0].replace(',', '')
        return ('Yes' if right else 'No') + ", it's " + ('about ' if rounded else '') + number + '.'
    except ZeroDivisionError:
        return "You can't divide by zero."
    except (ValueError, SyntaxError, OverflowError, MemoryError, RecursionError):
        return None


def insult(reply, text, opening):
    """Keep only sentences whose numbers he used himself, so the joke cannot contradict the answer."""
    figures = lambda words: {n.replace(',', '') for n in re.findall(r'\d+(?:[.,]\d+)*', words)}
    number = ''.join(re.findall(r'\d[\d.,]*\d|\d', opening)[:1])
    if number:
        reply = re.sub(rf"^(?:no|yes)?[\s,.]*(?:(?:that's|it's|the answer is)\s+)?(?:about\s+)?(?:{re.escape(number)}|{re.escape(number.replace(',', ''))})(?![\d.]\d)[\s.,;:!—-]*", '',
                       reply.replace('’', "'"), flags=re.I)
    kept = [part for part in re.split(r'(?<=[.!?])\s+', reply.strip()) if figures(part) <= figures(text)]
    reply = ' '.join(kept).strip()
    return reply[:1].upper() + reply[1:]
