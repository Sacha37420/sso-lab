import http from 'node:http';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { parseRequest, redact } from './lib/request.js';
import { prepareRunDir, removeRunDir } from './lib/spec.js';

// API (README.md) — appelants : le moteur lab-mcp et scripts/setup_unit.sh, qui
// composent la demande avec scripts/lib/runner_request.py.
//   GET  /healthz   {ok, busy}
//   POST /run       {app, path, domain, member_password, outsider_password}
//                   → [{file, title, status, message, durationMs}]
// 400 si la demande est mal formée ; 409 si un run tourne déjà. Une app sans
// test n'arrive jamais ici : c'est l'appelant qui le sait.

const execFileAsync = promisify(execFile);
const PORT = 4300;
const MAX_BODY = 16 * 1024;
// Environnement de Playwright : liste fermée, plus les E2E_* du run. NODE_PATH :
// le spec copié vit hors de /app, son import de '@playwright/test' ne
// résoudrait pas sans lui.
const BASE_ENV = {
  PATH: process.env.PATH,
  HOME: process.env.HOME ?? '/tmp',
  PLAYWRIGHT_BROWSERS_PATH: process.env.PLAYWRIGHT_BROWSERS_PATH,
  RUNNER_BANC: process.env.RUNNER_BANC ?? '',
  NODE_PATH: '/app/node_modules',
};

// Un seul run à la fois sur tout le lab (2 vCPU / 16 Go) ; le moteur attend
// son tour sur le 409.
let busy = false;

async function readJson(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw new Error('demande trop longue');
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
  } catch {
    throw new Error('demande illisible (JSON attendu)');
  }
}

async function run({ env, secrets }) {
  let dir;
  try {
    dir = prepareRunDir();
    let stdout = '';
    try {
      ({ stdout } = await execFileAsync(
        process.execPath,
        ['/app/node_modules/@playwright/test/cli.js', 'test',
          '--config', '/app/playwright.config.ts', '--reporter=json'],
        { cwd: '/app', env: { ...BASE_ENV, ...env, E2E_TEST_DIR: dir }, maxBuffer: 20 * 1024 * 1024 },
      ));
    } catch (err) {
      // Playwright sort avec un code non-nul dès qu'un test échoue : le
      // rapport JSON est quand même sur stdout, c'est lui qui fait foi.
      stdout = err.stdout ?? '';
      if (!stdout) throw err;
    }
    const cases = extractResults(JSON.parse(stdout), secrets);
    // Aucun cas = le spec n'a pas pu être chargé. Rendu tel quel, [] se lirait « aucun test ».
    if (!cases.length) throw new Error('Playwright n\'a joué aucun test');
    return cases;
  } catch (err) {
    throw new Error(redact(err.message ?? err, secrets));
  } finally {
    removeRunDir(dir);
  }
}

/** Aplati un rapport d'exécution en [{file, title, status, message, durationMs}]. */
function extractResults(report, secrets) {
  const out = [];
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) {
      for (const test of spec.tests ?? []) {
        const result = test.results?.[0];
        const passed = result?.status === 'passed';
        out.push({
          file: spec.file,
          title: spec.title,
          status: passed ? 'PASSED' : result?.status === 'timedOut' ? 'ERROR' : 'FAILED',
          message: redact(result?.error?.message, secrets),
          durationMs: result?.duration ?? null,
        });
      }
    }
    for (const sub of suite.suites ?? []) walk(sub);
  };
  for (const s of report.suites ?? []) walk(s);
  return out;
}

http.createServer(async (req, res) => {
  const reply = (code, data) => {
    res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
    res.end(JSON.stringify(data));
  };
  if (req.method === 'GET' && req.url === '/healthz') return reply(200, { ok: true, busy });
  if (req.method !== 'POST' || req.url !== '/run') return reply(404, { error: 'route inconnue' });
  let wanted;
  try {
    wanted = parseRequest(await readJson(req));
  } catch (err) {
    return reply(400, { error: err.message });
  }
  if (busy) return reply(409, { error: 'un run est déjà en cours sur ce runner' });
  busy = true;
  try {
    return reply(200, await run(wanted));
  } catch (err) {
    return reply(500, { error: err.message });
  } finally {
    busy = false;
  }
}).listen(PORT, () => console.log(`e2e-runner en écoute sur :${PORT}`));
