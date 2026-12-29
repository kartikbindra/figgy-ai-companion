// Serves the journal's own tools to Figgy on this computer. Figgy starts and stops it.
// The tools, database keys and time zone all come from the journal's folder, so Figgy never sees the keys.
import { createHash, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const { FIGGY_JOURNAL_FOLDER: folder, FIGGY_JOURNAL_TOKEN: token, FIGGY_JOURNAL_URL: address } = process.env;
const load = (path) => import(pathToFileURL(join(folder, path)).href);
const digest = (value) => createHash('sha256').update(value).digest();

async function start() {
  try {
    process.loadEnvFile(join(folder, '.env.local'));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const library = createRequire(join(folder, 'package.json'));
  const { McpServer } = library('@modelcontextprotocol/sdk/server/mcp.js');
  const { StreamableHTTPServerTransport } = library('@modelcontextprotocol/sdk/server/streamableHttp.js');
  const { name } = library('./package.json');
  const [{ tools }, { getDatabase }, { RequestError }] = await Promise.all(
    ['operations', 'supabase', 'http'].map((file) => load(`src/lib/server/${file}.js`)));
  getDatabase();

  const connect = async () => {
    const server = new McpServer({ name, version: '1.0.0' });
    for (const [tool, { title, description, schema, write, run }] of Object.entries(tools)) {
      server.registerTool(tool, { title, description, inputSchema: schema, annotations: { readOnlyHint: !write } }, async (input) => {
        try {
          const data = await run(input);
          const result = Array.isArray(data) ? { tags: data } : data;
          return { content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result };
        } catch (error) {
          const known = error instanceof RequestError;
          if (!known) console.error(new Date().toISOString(), tool, error?.code || error?.name);
          return { content: [{ type: 'text', text: known ? error.message : 'The journal is unavailable right now.' }], isError: true };
        }
      });
    }
    const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
    await server.connect(transport);
    return { server, transport };
  };

  const secret = digest(`Bearer ${token}`);
  const { hostname, port, pathname } = new URL(address);
  const web = createServer(async (request, response) => {
    const refuse = (status) => response.writeHead(status).end();
    if (!timingSafeEqual(digest(request.headers.authorization ?? ''), secret)) return refuse(401);
    if (request.url !== pathname) return refuse(404);
    if (request.method !== 'POST') return refuse(405);
    try {
      const { server, transport } = await connect();
      response.on('close', () => { void server.close(); });
      await transport.handleRequest(request, response);
    } catch (error) {
      console.error(new Date().toISOString(), error?.name);
      if (!response.headersSent) refuse(500);
    }
  });
  await new Promise((resolve, reject) => {
    web.once('error', reject);
    web.listen(Number(port), hostname.replace(/^\[|\]$/g, ''), resolve);
  });
}

// Figgy holds the other end of this pipe. When Figgy goes away, even in a crash, the journal server goes too.
process.stdin.on('end', () => process.exit()).on('error', () => process.exit()).resume();
start().then(() => console.log('READY'), (error) => {
  console.error(new Date().toISOString(), error?.message);
  console.log(`FAILED ${error?.code ?? ''}`);
  process.exit(1);
});
