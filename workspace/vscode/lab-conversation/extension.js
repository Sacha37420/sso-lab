// Disposition « conversation » (chantier « claude-code-app-builder », contrat v3, I2) —
// extension INTÉGRÉE à l'image lab-workspace, comme lab-essai.
//
// Elle n'agit QUE si l'espace de travail ouvert est CONV (/tmp/lab-ws/conversation.code-workspace,
// écrit par l'entrée de l'image à chaque démarrage, et ouvert par l'URL `?workspace=CONV` que
// compose le moteur). Ailleurs — VS Code complet (`?folder=…`) — elle ne fait rien.
//
// Ce que les réglages de CONV ne savent pas faire, elle le fait :
//   - fermer barre latérale, panneau, barre latérale secondaire et éditeurs restaurés ;
//   - ouvrir la conversation Claude Code (extension officielle d'Anthropic,
//     `claude-vscode.editor.open`) dans la zone principale, en pleine largeur ;
//   - en CONCEPTION, n'ouvrir la conversation qu'une fois le jeton App Builder remis à l'espace
//     (fichier /run/lab-conception/app-builder-token, posé par le service :8090) et la
//     configuration MCP de conception en place ; avant, afficher « En attente d'App Builder… ».
//     Elle ne lit JAMAIS le contenu du jeton : seulement la présence des fichiers.
//   - « Ouvrir VS Code complet » (bouton dans la barre de titre de l'éditeur, palette, lien de la
//     page d'attente) : rouvre la même fenêtre sur le dossier de travail (`?folder=…`).
// Rien n'est écrit : ni dans la maison, ni dans le projet, ni dans CONV.
'use strict';
const vscode = require('vscode');
const fs = require('fs');

const CONV = '/tmp/lab-ws/conversation.code-workspace';
const CONCEPTION = process.env.LAB_WS_MODE === 'conception';
const JETON = '/run/lab-conception/app-builder-token';
const MCP_CONCEPTION = '/work/conception/.mcp.json';
const OUVRIR_CLAUDE = 'claude-vscode.editor.open';

const pause = ms => new Promise(r => setTimeout(r, ms));
async function cmd(id, ...args) { try { return await vscode.commands.executeCommand(id, ...args); } catch { return undefined; } }

function estConv() {
  const f = vscode.workspace.workspaceFile;
  return !!f && f.path === CONV;
}
// Relié = jeton reçu ET configuration MCP en place (le service les pose ensemble). Présence seule.
function relie() {
  try { fs.statSync(JETON); fs.statSync(MCP_CONCEPTION); return true; } catch { return false; }
}

async function range() {
  await cmd('workbench.action.closeSidebar');
  await cmd('workbench.action.closePanel');
  await cmd('workbench.action.closeAuxiliaryBar');
}

async function ouvreClaude() {
  await range();
  // Appel « programmatique » (6e argument, relevé dans l'extension 2.1.296) : la conversation
  // s'ouvre dans la zone principale SANS que l'extension réécrive `claudeCode.preferredLocation`
  // dans les réglages UTILISATEUR (elle le fait pour une ouverture manuelle) — la maison reste intacte.
  await cmd(OUVRIR_CLAUDE, undefined, undefined, undefined, undefined, undefined, { programmatic: 'pin-to-panel' });
  // L'extension de Claude peut révéler sa vue ou un panneau en s'activant : on range encore,
  // puis on réunit les groupes pour que la conversation occupe toute la largeur.
  for (const ms of [800, 2500]) {
    await pause(ms);
    await range();
    await cmd('workbench.action.joinAllGroups');
  }
}

const PAGE_ATTENTE = `<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); background: var(--vscode-editor-background);
         display: flex; align-items: center; justify-content: center; min-height: 90vh; margin: 0; padding: 16px; box-sizing: border-box; }
  main { max-width: 520px; }
  h1 { font-size: 1.2rem; }
  a { display: inline-flex; align-items: center; min-height: 44px; color: var(--vscode-textLink-foreground); }
</style></head>
<body><main>
  <h1 id="attente">En attente d'App Builder…</h1>
  <p>Cet espace attend que App Builder le relie à votre spec. Gardez ouvert l'onglet d'App Builder :
  la conversation avec Claude s'ouvrira ici d'elle-même.</p>
  <p><a href="command:lab-conversation.vscodeComplet">Ouvrir VS Code complet</a></p>
</main></body></html>`;

async function attendApp(context) {
  const panneau = vscode.window.createWebviewPanel('labAttente', 'Claude — en attente', vscode.ViewColumn.One,
    { enableScripts: false, enableCommandUris: ['lab-conversation.vscodeComplet'] });
  panneau.webview.html = PAGE_ATTENTE;
  context.subscriptions.push(panneau);
  let ferme = false;
  panneau.onDidDispose(() => { ferme = true; });
  while (!relie()) {
    await pause(1000);
  }
  if (!ferme) panneau.dispose();
  await ouvreClaude();
}

async function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand('lab-conversation.vscodeComplet', async () => {
      const dossier = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
      if (dossier) await cmd('vscode.openFolder', dossier.uri, { forceNewWindow: false });
    }),
    vscode.commands.registerCommand('lab-conversation.ouvrir', async () => {
      if (CONCEPTION && !relie()) { vscode.window.showInformationMessage("En attente d'App Builder…"); return; }
      await ouvreClaude();
    }),
  );
  if (!estConv()) return;
  await cmd('setContext', 'lab.conversation', true);
  await range();
  await cmd('workbench.action.closeAllEditors');
  // Sans `await` : l'activation rend la main tout de suite (l'attente peut durer).
  if (CONCEPTION && !relie()) attendApp(context).catch(() => {});
  else ouvreClaude().catch(() => {});
}

function deactivate() {}

module.exports = { activate, deactivate };
