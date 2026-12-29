// Shared by the offline parser test and scripts/pilot_comic_tools.py.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {commandFromTool,parseCommand} from '../renderer/commands.js';

const load = name => JSON.parse(readFileSync(new URL('./'+name,import.meta.url),'utf8'));
export const cases = load('vague-requests.json'), holdout = load('vague-holdout.json'), jobs = load('job-requests.json');
export function matches(actual, expected) {
  if (!expected||!actual) return !expected&&!actual;
  return Object.entries(expected).every(([key,value])=>typeof value==='string'&&['query','content','message','target'].includes(key)
    ? String(actual[key]).toLowerCase().includes(value.toLowerCase()) : actual[key]===value);
}

// With a JSON list of model calls on stdin, report how each one resolves in the desktop.
if (import.meta.url===pathToFileURL(process.argv[1]).href) {
  const calls = JSON.parse(readFileSync(0,'utf8')||'{}');
  console.log(JSON.stringify((process.argv.includes('--holdout')?holdout:process.argv.includes('--jobs')?jobs:cases).map(({text,expect})=>{
    const parsed = parseCommand(text);
    const command = parsed??(calls[text]?.name==='do_task' ? {type:'job'} : calls[text] ? commandFromTool(calls[text],text) : null);
    return {text,expect,command,by:parsed?'parser':'model',ok:matches(command,expect)};
  })));
}
