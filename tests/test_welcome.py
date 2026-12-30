"""The welcome page's list of tools has to match what Figgy can really call."""
import json
from pathlib import Path
import re

from services.agent import journal
from services.agent.tools import SPECS
from services.comic import qwen


PAGE = Path(__file__).parents[1] / 'apps' / 'figgy-welcome'


def names(specs):
    return {item['function']['name'] for item in specs}


def test_every_tool_is_on_the_page_and_no_other():
    source = (PAGE / 'can.js').read_text(encoding='utf-8')
    shown = re.findall(r"^    \['(\w+)','", source[:source.index('export const PRODUCTS')], re.M)
    # do_task only opens the door to the job tools. A friend has the built-in journal, which has no vault.
    assert sorted(shown) == sorted(names(qwen.TOOLS) - {'do_task'} | names(SPECS) | names(journal.OWN_SPECS))


def test_what_the_page_tells_you_to_say_reaches_the_job_tools():
    source = (PAGE / 'can.js').read_text(encoding='utf-8')
    said = dict(re.findall(r"^    \['(\w+)','[^']*','([^']*)'", source[:source.index('export const PRODUCTS')], re.M))
    for name in names(SPECS) | names(journal.OWN_SPECS):
        assert qwen.intent(said[name]) == 'request', said[name]


def test_the_recorded_jobs_use_real_tools_and_the_words_of_the_app():
    labels = dict(re.findall(r"(\w+):'([^']+)'", (PAGE.parent / 'figgy-desktop/renderer/tools.js').read_text(encoding='utf-8').split('JOB_STEPS = {')[1].split('};')[0]))
    for job in json.loads((PAGE / 'jobs.json').read_text(encoding='utf-8')):
        assert (job['steps'] or job.get('yes')) and job['answer'] and job['insult'] and job['seconds'] > 0 and bool(job.get('asks')) == bool(job.get('yes'))
        assert all(labels[tool] == label for tool, label in [*job['steps'], *job.get('yes', [])])


def test_the_built_page_is_up_to_date():
    """Run `node scripts/build_welcome.mjs` when this fails."""
    built, source = ((PAGE / name).read_text(encoding='utf-8') for name in ('welcome.html', 'index.html'))
    assert built.startswith(source.split('<script type="module"')[0])
    for job in json.loads((PAGE / 'jobs.json').read_text(encoding='utf-8')):
        assert job['insult'][:25] in built
