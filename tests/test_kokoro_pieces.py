"""Speech in pieces: where it is cut, when it may start, and what the app receives."""
import struct
import unittest
from unittest.mock import patch

import numpy as np

from services.inference.jobs import JobError
from services.providers import kokoro_pieces as pieces, kokoro_speech


class KokoroPiecesTests(unittest.TestCase):
    def test_pieces_cover_the_sentence_and_leave_no_scrap(self):
        for frames in range(1, 700):
            cut = pieces.cut(frames)
            self.assertEqual((cut[0][0], cut[-1][1]), (0, frames))
            self.assertTrue(all(before[1] == after[0] for before, after in zip(cut, cut[1:])))
            self.assertTrue(len(cut) == 1 or cut[-1][1] - cut[-1][0] >= pieces.SHORTEST)
            self.assertEqual(len(cut) == 1, frames < pieces.WHOLE)  # Short sentences would lose their loudness.

    def test_trimming_in_pieces_matches_trimming_the_whole(self):
        noise = np.random.default_rng(3)
        for quiet_start, quiet_middle, quiet_end in ((0, 0, 0), (6000, 9000, 17000), (30000, 40000, 200), (500, 100, 30000)):
            loud = noise.integers(-9000, 9000, 20000)
            whole = np.concatenate([np.zeros(quiet_start), loud, np.zeros(quiet_middle), loud, np.zeros(quiet_end)]).astype('i2')
            for size in (3000, 14400, 28800):
                trimmer = pieces.Trimmer()
                heard = np.concatenate([trimmer.add(whole[at:at + size]) for at in range(0, len(whole), size)])
                np.testing.assert_array_equal(heard, kokoro_speech.trim(whole))

    def test_silence_alone_plays_nothing(self):
        self.assertEqual(len(pieces.Trimmer().add(np.zeros(9000, 'i2'))), 0)

    def test_the_wait_is_just_long_enough(self):
        self.assertEqual(pieces.hold(.4, [], []), 0)
        self.assertEqual(pieces.hold(.4, [.3, .3], [1.2, 1.2]), 0)
        self.assertAlmostEqual(pieces.hold(.4, [1, 1], [1.2, 1.2]), .6)
        # Slower than speech: each later piece adds to the wait.
        self.assertAlmostEqual(pieces.hold(.4, [1.5, 1.5, 1.5], [1.2, 1.2, .5]), 1.7)

    def test_every_blend_has_levels(self):
        with np.load(pieces.LEVELS) as levels:
            for voice in kokoro_speech.BLENDS:
                self.assertEqual(levels[voice + '.gain'].shape, levels[voice + '.shift'].shape)
                self.assertTrue(np.isfinite(levels[voice + '.gain']).all())

    def stream(self, work, **body):
        with patch.object(kokoro_speech, 'available', return_value=True), \
                patch.object(pieces, '_work', side_effect=lambda *_given: iter(work())), \
                patch.object(kokoro_speech, '_use_threads'):
            return list(pieces.stream({'text': 'Hello.', 'persona': 'bm_puck_fable', **body}))

    def test_the_app_gets_size_wait_and_sound_and_no_empty_piece(self):
        sound = np.array([1, -2, 3], 'i2')
        frames = self.stream(lambda: [(sound[:0], 0), (sound, .5), (sound[:1], 0)])
        self.assertEqual([struct.unpack('<If', frame[:8]) for frame in frames], [(6, .5), (2, 0)])
        self.assertEqual(frames[0][8:], sound.tobytes())

    def test_problems_are_reported_before_the_reply_starts(self):
        def broken():
            raise RuntimeError('no model')
            yield

        for work in (broken, lambda: []):
            with self.subTest(work=work), self.assertRaises(JobError) as error:
                self.stream(work)
            self.assertEqual(error.exception.status, 502)
        for body in ({'persona': 'am_puck'}, {'text': ' '}, {'rate': 9}, {'extra': 1}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.stream(lambda: [], **body)


if __name__ == '__main__':
    unittest.main()
