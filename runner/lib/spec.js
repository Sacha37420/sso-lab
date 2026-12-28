import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// Ce que le runner exécute : TOUJOURS le spec du gabarit, que seul le
// superutilisateur écrit. Le dépôt d'une app n'est même pas visible d'ici.
export const SPEC_NAME = 'cloisonnement.spec.ts';
export const TEMPLATE_SPEC = path.join('/spec', SPEC_NAME);

/** Copie le spec du gabarit dans un dossier temporaire neuf, propre à ce run.
 * Rend le chemin du dossier (à passer en E2E_TEST_DIR, puis à removeRunDir). */
export function prepareRunDir(templateSpec = TEMPLATE_SPEC, tmpRoot = os.tmpdir()) {
  const dir = fs.mkdtempSync(path.join(tmpRoot, 'lab-runner-'));
  try {
    fs.copyFileSync(templateSpec, path.join(dir, SPEC_NAME));
  } catch (err) {
    removeRunDir(dir);
    throw new Error(`spec du gabarit illisible (${templateSpec}) : ${err.code ?? err}`);
  }
  return dir;
}

export function removeRunDir(dir) {
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
}
