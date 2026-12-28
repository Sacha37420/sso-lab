import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { redact } from './lib/request.js';

// Un passage de parcours d'essai, dans un conteneur jetable (scripts/app-preview-e2e.sh).
// Entrée standard : {domain, name, user, password, files: [{name, text}]}
// Dernière ligne de sortie : PARCOURS={"cases": […]} ou PARCOURS={"error": "…"}
//
// Le code des scénarios n'est pas de confiance. Il tourne avec le compte jetable de CE passage, qui
// n'ouvre que l'essai, et rien d'autre : ni dépôt, ni secret du lab, ni l'API de lab-runner. Il
// pourrait fausser son propre verdict : celui-ci n'ouvre donc jamais une porte de déploiement.
const wanted = JSON.parse(readFileSync(0, 'utf8'));
const finish = (result) => { console.log(`PARCOURS=${JSON.stringify(result)}`); process.exit(0); };
const clean = (text, max) => redact(String(text ?? '').replace(/\u001b\[[0-9;]*[A-Za-z]/g, ''), [wanted.password]).slice(0, max);

mkdirSync('/tmp/parcours', { mode: 0o700 });
for (const { name, text } of wanted.files) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]*\.ts$/.test(name)) finish({ error: 'nom de scénario inattendu' });
  writeFileSync(`/tmp/parcours/${name}`, text);
}
const origin = `https://${wanted.domain}`;
const run = spawnSync(process.execPath,
  ['/app/node_modules/@playwright/test/cli.js', 'test', '--config', '/app/parcours.config.ts'], {
    cwd: '/app', stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 20 * 1024 * 1024,
    env: {
      PATH: process.env.PATH, HOME: '/tmp', NODE_PATH: '/app/node_modules',
      PLAYWRIGHT_BROWSERS_PATH: process.env.PLAYWRIGHT_BROWSERS_PATH,
      RUNNER_BANC: process.env.RUNNER_BANC ?? '',
      ESSAI_DOMAINE: wanted.domain, ESSAI_CLIENT: wanted.name,
      ESSAI_URL: `${origin}/${wanted.name}/`, ESSAI_API_URL: `${origin}/${wanted.name}-api/`,
      ESSAI_COMPTE: wanted.user, ESSAI_PASSWORD: wanted.password,
    },
  });
let report;
try {
  report = JSON.parse(readFileSync('/tmp/rapport.json', 'utf8'));
} catch {
  finish({ error: clean(`Playwright n'a rendu aucun rapport : ${run.stderr} ${run.stdout}`, 2000) });
}

const cases = [];
const walk = (suite, titles) => {
  for (const spec of suite.specs ?? []) {
    for (const test of spec.tests ?? []) {
      const result = test.results?.at(-1);
      // Ce que montrait la page au moment de l'échec, en texte (Playwright, « error-context »).
      const context = result?.attachments?.find((a) => a.name === 'error-context');
      let page = '';
      try { if (context?.path) page = readFileSync(context.path, 'utf8'); } catch { /* facultatif */ }
      const passed = result?.status === 'passed' && test.status === 'expected';
      cases.push({
        title: clean([...titles, spec.title].join(' › '), 300),
        status: test.status === 'skipped' || !result ? 'SKIPPED' : passed ? 'PASSED' : 'FAILED',
        message: passed ? '' : clean((result?.errors ?? []).map((e) => e.message).join('\n'), 3000),
        page: passed ? '' : clean(page, 4000),
        duration_ms: result?.duration ?? null,
      });
    }
  }
  for (const sub of suite.suites ?? []) walk(sub, [...titles, sub.title]);
};
for (const suite of report.suites ?? []) walk(suite, [suite.title]);
const errors = (report.errors ?? []).map((e) => e.message).join('\n');
if (!cases.length || (errors && cases.every((c) => c.status === 'SKIPPED'))) {
  finish({ error: clean(errors || 'aucun test dans les scénarios', 3000) });
}
finish({ cases, error: clean(errors, 1000) });
