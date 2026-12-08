import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from services.personality.compose import Personality
from services.storage.store import Store


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'memory.sqlite3'
        self.store = Store(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def learn(self, message, reply='An actual test-only reply.', *, memory=True, status='complete'):
        conversation = self.store.create()
        key = uuid.uuid4().hex
        snapshot = {'id': uuid.uuid4().hex, 'status': 'queued', 'outputs': {'reply': reply},
            'request': {'kind': 'chat', 'conversation_id': conversation['id'], 'prompt': message,
                        'provenance': json.dumps({'settings': Personality.parse({'memory': memory}).document()})}}
        self.store.bind(snapshot, key, hashlib.sha256(message.encode()).hexdigest())
        snapshot['status'] = status
        snapshot['memory_update'] = self.store.finish(snapshot)
        return snapshot

    def test_experiences_are_sourced_and_searchable_across_conversations(self):
        saved = self.learn('Yesterday my printer jammed right before my presentation. It was ridiculous.')
        found = self.store.recall('How is that printer behaving?')
        episode = next(item for item in found if item['kind'] == 'episode')
        self.assertIn('User said:', episode['content'])
        self.assertIn('printer jammed', episode['content'])
        self.assertEqual(episode['source_turn'], saved['id'])
        self.assertGreater(saved['memory_update']['learned_count'], 0)
        persisted = self.store.conversation(saved['request']['conversation_id'])['turns'][0]
        self.assertEqual(persisted['memory_update'], saved['memory_update'])

    def test_multiple_interests_do_not_overwrite_each_other(self):
        self.learn('I enjoy pottery.')
        self.learn('I love photography.')
        facts = [item['content'] for item in self.store.memories() if item['kind'] == 'fact']
        self.assertIn('Enjoys pottery', facts)
        self.assertIn('Enjoys photography', facts)

    def test_preference_feedback_is_persistent_but_temporary_requests_are_not(self):
        self.learn('Do you even stop asking questions?')
        found = self.store.recall('Good morning.')
        self.assertTrue(any(item['kind'] == 'preference' and 'fewer follow-up questions' in item['content'] for item in found))
        self.learn('No more jokes tonight. I am tired.')
        self.assertFalse(any(item['key'] == 'preference:humor' for item in self.store.memories()))

    def test_relationship_mention_is_not_lost_inside_a_question(self):
        self.learn('What should I gift my long-distance relationship girlfriend?')
        found = self.store.recall('Any ideas for my partner?')
        self.assertTrue(any('long-distance girlfriend' in item['content'] for item in found))

    def test_backfill_honors_historical_memory_setting_and_deleted_memories_stay_deleted(self):
        enabled = self.learn('I enjoy woodworking.')
        disabled = self.learn('I enjoy skydiving.', memory=False)
        with self.store.connect() as db:
            db.execute('DELETE FROM memories')
            db.execute('DELETE FROM memory_processed_turns')
            db.execute('PRAGMA user_version=2')
        restored = Store(self.path)
        self.assertTrue(any('woodworking' in item['content'] for item in restored.memories()))
        self.assertFalse(any('skydiving' in item['content'] for item in restored.memories()))
        for item in restored.memories():
            restored.delete_memory(item['id'])
        self.assertEqual(Store(self.path).memories(), [])
        self.assertEqual(restored.memory_status()['processed_turns'], 2)

    def test_failed_stopped_and_disabled_turns_do_not_learn(self):
        self.learn('I enjoy astronomy.', status='failed')
        self.learn('I enjoy painting.', status='stopped')
        self.learn('I enjoy cooking.', memory=False)
        self.assertEqual(self.store.memories(), [])
        self.assertEqual(Store(self.path).memories(), [])

    def test_fts_searches_beyond_the_recent_memory_page(self):
        with self.store.connect() as db:
            db.execute("INSERT INTO memories(key,content) VALUES ('old-target','Enjoys telescope making')")
            db.executemany('INSERT INTO memories(key,content) VALUES (?,?)', [(f'filler-{i}', f'Unrelated filler {i}') for i in range(250)])
        self.assertFalse(any('telescope' in item['content'] for item in self.store.memories()))
        self.assertTrue(any('telescope' in item['content'] for item in self.store.recall('Telescopes are interesting.')))

    def test_recall_does_not_turn_one_off_requests_or_bot_claims_into_identity_facts(self):
        self.learn('Could you write a fictional story where my name is Alex and I live in Paris?', 'Your name is Alex and you live in Paris.')
        facts = [item for item in self.store.memories() if item['kind'] == 'fact']
        self.assertEqual(facts, [])
        self.assertTrue(any(item['kind'] == 'episode' for item in self.store.memories()))

    def test_generic_recall_and_roast_requests_do_not_pollute_long_term_memory(self):
        self.learn('What do you know about me?')
        self.learn('Roast me, but do you even know who I am?')
        self.assertEqual(self.store.memories(), [])

    def test_broad_personal_recall_uses_compact_user_quotes_not_old_bot_claims(self):
        self.learn('Yesterday I chose to cancel my plans and spend time by myself. It felt peaceful.', 'A long test-only generated observation. ' * 20)
        found = self.store.recall('What do you remember about me?')
        episode = next(item for item in found if item['kind'] == 'episode')
        self.assertIn('cancel my plans', episode['context_content'])
        self.assertLessEqual(len(episode['context_content']), 160)
        self.assertNotIn('test-only generated', episode['context_content'])
