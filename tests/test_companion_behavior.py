"""Behavior contracts, context retention, and chat/experiment decoding isolation."""
import unittest
from unittest.mock import patch

from services.conversations.service import CompanionService
from services.inference.work import GenerationOptions, Message
from services.mean.prompt import NAME, SYSTEM
from services.personality.compose import Personality
from services.personality.private_labels import PrivateNameStream, _compile_label


class BudgetRuntime:
    def __init__(self, limit=768):
        self.limit = limit

    def status(self):
        return {'max_input_tokens': self.limit, 'state': 'ready'}

    def count_tokens(self, messages):
        return sum(len(m.content.split()) + 4 for m in messages)


def turn(user, reply, status='complete'):
    return {'status': status, 'request': {'prompt': user}, 'outputs': {'reply': reply}}


class CompanionBehaviorTests(unittest.TestCase):
    @patch('services.personality.private_labels._label_patterns', return_value=_compile_label('Private.Journal'))
    def test_companion_replaces_the_private_journal_name_in_prompt_and_stream(self, _patterns):
        private_name = 'Private.Journal'
        service = CompanionService(BudgetRuntime(), None, None)
        messages, _ = service.context(
            f'Which tools use {private_name}?', Personality(),
            [turn(f'Is that {private_name}?', f'Use {private_name}.')],
            [{'id': 1, 'key': 'journal', 'content': f'Use {private_name}', 'relevance': 1}],
            companion=True)
        self.assertTrue(all(private_name not in message.content for message in messages))
        self.assertEqual(messages[-1].content, 'Which tools use journal?')
        self.assertEqual(messages[-2].content, 'Use journal.')

        reply = f'Saved to {private_name}. Enjoy life.'
        for split in range(len(reply) + 1):
            with self.subTest(split=split):
                stream = PrivateNameStream()
                actual = stream.feed(reply[:split]) + stream.feed(reply[split:]) + stream.finish()
                self.assertEqual(actual, 'Saved to journal. Enjoy life.')

    def test_there_is_one_personality_and_experiments_leave_out_his_name(self):
        service = CompanionService(BudgetRuntime(), None, None)
        messages, _ = service.context('Hello.', Personality(), companion=True)
        self.assertEqual(messages[0].content, SYSTEM)
        self.assertIn(NAME, SYSTEM)
        experiment, _ = service.context('Hello.', Personality())
        self.assertNotIn(NAME, experiment[0].content)

    def test_recent_exchange_survives_optional_memory_and_demonstration(self):
        runtime = BudgetRuntime()
        service = CompanionService(runtime, None, None)
        settings = Personality.parse({'preferences': 'Please listen before offering advice.'})
        newest = turn('Please just listen.', 'Of course.')
        system = settings.render(companion=True)
        base = [Message('system', system), Message('user', 'Please just listen.'),
                Message('assistant', 'Of course.'), Message('user', 'That helps.')]
        runtime.limit = runtime.count_tokens(base) + 2
        memories = [{'id': 1, 'key': 'user_name', 'content': 'Name: ' + 'long ' * 100}]
        messages, report = service.context('That helps.', settings, [newest], memories, companion=True)
        self.assertEqual([m.content for m in messages[-3:]], ['Please just listen.', 'Of course.', 'That helps.'])
        self.assertEqual(report['memory_ids'], [])
        self.assertIn(settings.preferences, messages[0].content)
        self.assertLessEqual(report['used'], runtime.limit)

    def test_history_is_a_contiguous_suffix_and_excludes_partial_turns(self):
        runtime = BudgetRuntime()
        service = CompanionService(runtime, None, None)
        settings = Personality()
        newest = turn('new user', 'new reply')
        system = settings.render(companion=True)
        base = [Message('system', system), Message('user', 'new user'),
                Message('assistant', 'new reply'), Message('user', 'next')]
        runtime.limit = runtime.count_tokens(base)
        history = [turn('old', 'old'), turn('huge ' * 200, 'reply'), turn('partial', 'partial', 'stopped'), newest]
        messages, report = service.context('next', settings, history, companion=True)
        self.assertEqual([m.content for m in messages[1:]], ['new user', 'new reply', 'next'])
        self.assertEqual(report['retained_turns'], 1)
        self.assertEqual(report['omitted_turns'], 2)

    def test_only_relevant_facts_are_selected(self):
        service = CompanionService(BudgetRuntime(), None, None)
        memories = [{'id': 1, 'key': 'interest', 'content': 'Enjoys pottery'},
                    {'id': 2, 'key': 'location', 'content': 'Lives in Pune'}]
        messages, report = service.context('Any ideas for a pottery project?', Personality(), memories=memories, companion=True)
        self.assertEqual(report['memory_ids'], [1])
        self.assertIn('Enjoys pottery', messages[0].content)
        self.assertNotIn('Lives in Pune', messages[0].content)

    def test_mandatory_preferences_are_rejected_rather_than_truncated(self):
        service = CompanionService(BudgetRuntime(20), None, None)
        with self.assertRaisesRegex(ValueError, 'speaking preferences'):
            service.context('Hello', Personality.parse({'preferences': 'Use clear language.'}), companion=True)

    def test_new_settings_validate_and_older_settings_receive_defaults(self):
        settings = Personality.parse({'persona': 'existentialist', 'intensity': .85, 'mood': True, 'fusion': {'homelander': 1}})
        self.assertEqual(settings.preferences, '')
        self.assertEqual(settings.temperature, .65)
        self.assertEqual(settings, Personality())  # a chat saved with a removed personality carries on with this one
        for bad in ({'temperature': True}, {'temperature': float('nan')}, {'temperature': -1},
                    {'temperature': 1.3}, {'preferences': []}, {'preferences': 'x' * 601}):
            with self.subTest(settings=bad), self.assertRaises(ValueError):
                Personality.parse(bad)

    def test_sampling_options_are_immutable_validated_and_greedy_by_default(self):
        self.assertEqual(GenerationOptions().transformers_kwargs(), {'do_sample': False})
        sampled = GenerationOptions(.65).transformers_kwargs()
        self.assertTrue(sampled['do_sample'])
        self.assertEqual(sampled['temperature'], .65)
        for kwargs in ({'temperature': True}, {'top_p': 0}, {'context_window': 100000}):
            with self.assertRaises(ValueError):
                GenerationOptions(**kwargs)

    def test_context_budget_reserves_the_actual_output_allowance(self):
        runtime = BudgetRuntime(8192)
        runtime.status = lambda: {'companion_input_budget': 7936, 'companion_context_window': 8192, 'max_input_tokens': 2048, 'state': 'ready'}
        service = CompanionService(runtime, None, None)
        _, report = service.context('Hello', Personality.parse({'max_tokens': 4096}), companion=True)
        self.assertEqual(report['budget'], 8192 - 4096 - 256)
        self.assertEqual(report['output_allowance'], 4096)
