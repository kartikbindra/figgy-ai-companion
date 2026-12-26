import assert from 'node:assert/strict';
import test from 'node:test';
import { splitSentences } from '../renderer/sentences.js';

test('splits a reply into sentences without losing or repeating words', () => {
  const text = 'You slept through it again. The alarm has given up on you! Who can blame it?';
  assert.deepEqual(splitSentences(text),
    ['You slept through it again.', 'The alarm has given up on you!', 'Who can blame it?']);
  assert.equal(splitSentences(text).join(' '), text);
});

test('keeps decimals, abbreviations, initials and ellipses together', () => {
  for (const text of ['It costs 3.50 and rising.', 'Ask Dr. Strange about it.', 'J. K. Rowling would pass.',
    'Fruit, e.g. Apples, is beyond you.', 'You tried... And then you stopped.', 'It took approx. five minutes.']) {
    assert.deepEqual(splitSentences(text), [text]);
  }
});

test('joins a very short opening to the next sentence', () => {
  assert.deepEqual(splitSentences('No. You will not finish that book.'), ['No. You will not finish that book.']);
  assert.deepEqual(splitSentences('  '), []);
});

test('keeps quotes with their sentence and leaves no unspeakable piece', () => {
  assert.deepEqual(splitSentences('"Tomorrow, surely." Said every failure ever.'),
    ['"Tomorrow, surely."', 'Said every failure ever.']);
  assert.deepEqual(splitSentences('That is the whole plan. **'), ['That is the whole plan. **']);
});

test('cuts a long opening at its first pause, and only the opening', () => {
  const long = 'You are like a man at sea, sleeping through your own doom, and proud of it.';
  assert.deepEqual(splitSentences(long + ' ' + long), ['You are like a man at sea,',
    'sleeping through your own doom, and proud of it.', long]);
  assert.deepEqual(splitSentences('Your code broke in production\u2014just like every other plan you have had.'),
    ['Your code broke in production\u2014', 'just like every other plan you have had.']);
  const figure = 'The answer is 3,750 and you still could not have worked that out alone.';
  assert.deepEqual(splitSentences(figure), [figure]);
});

test('keeps each request under the speech limit', () => {
  const pieces = splitSentences('word '.repeat(2000));
  assert.ok(pieces.every(piece => piece.length <= 3400));
  assert.equal(pieces.join(' '), 'word '.repeat(2000).trim());
});
