import unittest

from services.comic import humor_set


def problems(text, kept_back=()):
    return [problem for _, problem in humor_set.check(list(humor_set.parse(text)), kept_back)]


class HumorSetTest(unittest.TestCase):
    def test_reads_history_heat_and_tools(self):
        chat, tool = humor_set.parse('# chat\nI bought a bin. >> It suits you. >> It fell over. => It saw your damn room.\n'
                                     '# tool\npause the music for me => music_control {"action": "pause"}')
        self.assertEqual((chat['history'], chat['he']), (['I bought a bin.', 'It suits you.'], 'It fell over.'))
        self.assertEqual((chat['heat'], chat['mode']), (2, 'trash talk'))
        self.assertEqual((tool['tool'], tool['arguments']), ('music_control', {'action': 'pause'}))

    def test_a_broken_line_is_refused(self):
        for text in ('# roast\nno arrow here', '# roast\none >> two => three words here', '# unknown\na => b'):
            with self.assertRaises(ValueError):
                list(humor_set.parse(text))

    def test_clean_records_pass(self):
        self.assertEqual(problems('# roast\nI wore new white shoes and it rained. => The sky saw the receipt.'), [])

    def test_rule_breakers_are_found(self):
        self.assertIn('worn phrase', problems("# roast\nI lost at chess. => You're still losing to wood."))
        self.assertIn('31 words', problems('# roast\nI lost at chess. => ' + ' '.join(f'w{n}' for n in range(31))))
        self.assertIn('swearing in a serious reply', problems('# serious\nMy cat died last night. => Damn.'))
        self.assertIn('the app reads this as sad', problems('# roast\nMy uncle died. => Good timing.'))
        self.assertIn('the app answers this with the helpline reply', problems("# dark humor\nWe're all going to die someday. => True."))
        self.assertIn('does not fit the tool', problems('# tool\npause the music for me => music_control {"song": "x"}'))
        self.assertTrue(any(p.startswith('shares') for p in problems('# roast\nOne. => The bin has left the building.\nTwo. => So the bin has left the room.')))

    def test_test_lines_are_kept_out(self):
        held = [set(humor_set.words('I bought a standing desk and I sit on it.'))]
        self.assertIn('too close to a test line', problems('# roast\nI bought a standing desk and I sit on it! => Bold.', held))


if __name__ == '__main__':
    unittest.main()
