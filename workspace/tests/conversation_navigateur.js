// conversation_navigateur.js — la disposition « conversation » de VS Code (contrat
// « claude-code-app-builder » v3, I2), vue dans un vrai navigateur, à travers une passerelle.
//
//   PAGE_URL   http://<passerelle>:8080/ws/<uid>/?workspace=… (ou ?folder=… pour VS Code complet)
//   COOKIE     nom=valeur du cookie d'espace accepté par le faux forward_auth
//   LARGEUR    largeur de la fenêtre (1280 par défaut)
//   ATTENTE_S  délai laissé à l'éditeur et aux extensions (25 s par défaut)
//   CAPTURES   dossier où écrire la capture (facultatif) ; NOM : nom de la capture
//   SIGNAL     si posé : écrit « ACTION <SIGNAL> » après la première capture, attend que le
//              fichier /signal/<SIGNAL> existe (posé par verify.sh), puis relève et capture encore
//   CLIC_COMPLET  si posé : clique « Ouvrir VS Code complet » et relève l'URL obtenue
//
// Rend « RESULTAT <json> » : parties de l'interface visibles, onglets, présence de la conversation
// Claude (webview de l'extension d'Anthropic), texte d'attente, bouton « Ouvrir VS Code complet »,
// défilement horizontal, largeur de la zone d'édition.
'use strict';
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const pause = ms => new Promise(r => setTimeout(r, ms));

async function releve(page) {
  const etat = await page.evaluate(() => {
    const vis = sel => { const e = document.querySelector(sel); if (!e) return false; const b = e.getBoundingClientRect(); const s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
    const ed = document.querySelector('.part.editor');
    const eb = ed ? ed.getBoundingClientRect() : { width: 0 };
    return {
      activitybar: vis('.part.activitybar'), sidebar: vis('.part.sidebar'), panel: vis('.part.panel'),
      auxiliarybar: vis('.part.auxiliarybar'), statusbar: vis('.part.statusbar'),
      onglets: [...document.querySelectorAll('.tabs-container .tab .label-name, .title-label .label-name, .editor-group-container .title .label-name')].map(e => e.textContent.trim()).filter(Boolean),
      boutonComplet: [...document.querySelectorAll('.editor-actions .action-label, .title-actions .action-label')].some(a => /Ouvrir VS Code complet/.test(a.getAttribute('aria-label') || a.title || '')),
      largeurEditeur: Math.round(eb.width), largeurFenetre: window.innerWidth,
      debordement: document.documentElement.scrollWidth > window.innerWidth,
      webviews: document.querySelectorAll('iframe.webview').length,
      explorateur: !!document.querySelector('.explorer-folders-view'),
    };
  });
  // Contenu des webviews (cadre extérieur → #active-frame) : on cherche les textes connus.
  etat.textesWebviews = [];
  for (const f of page.frames()) {
    if (f === page.mainFrame()) continue;
    try {
      const t = await f.evaluate(() => (document.body && document.body.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400));
      if (t) etat.textesWebviews.push(t);
    } catch { /* cadre détaché */ }
  }
  etat.attente = etat.textesWebviews.some(t => t.includes("En attente d'App Builder"));
  // La conversation de l'extension d'Anthropic : onglet « Claude Code » et sa webview. Sans compte
  // connecté (aucun identifiant n'est utilisé en essai), elle affiche son panneau de connexion.
  etat.connexionClaude = etat.textesWebviews.some(t => t.includes('How do you want to log in') || t.includes('Claude.ai Subscription'));
  etat.claude = etat.onglets.some(o => /Claude/i.test(o)) && etat.connexionClaude && !etat.attente;
  etat.url = page.url();
  return etat;
}

(async () => {
  const url = new URL(process.env.PAGE_URL);
  const largeur = parseInt(process.env.LARGEUR || '1280', 10);
  const attente = parseInt(process.env.ATTENTE_S || '25', 10) * 1000;
  const [nom, valeur] = String(process.env.COOKIE || '').split('=');
  const prefixe = url.pathname.replace(/[^/]*$/, '');
  const nomCapture = process.env.NOM || `conversation-${largeur}`;
  const r = { erreurs: [], horsPrefixe: [] };
  // Les webviews de VS Code exigent un contexte sûr (crypto.subtle, service worker) : en essai, le
  // navigateur partage l'espace réseau de la passerelle et l'appelle par http://localhost, origine
  // sûre comme le serait https://<DOMAIN> en service.
  const browser = await chromium.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const ctx = await browser.newContext({ viewport: { width: largeur, height: largeur < 600 ? 780 : 860 }, isMobile: largeur < 600, hasTouch: largeur < 600 });
    await ctx.addCookies([{ name: nom, value: valeur, domain: url.hostname, path: prefixe }]);
    const page = await ctx.newPage();
    page.on('request', q => { const u = new URL(q.url()); if ((u.protocol === 'http:' || u.protocol === 'https:' || u.protocol === 'ws:') && u.host !== url.host && !u.host.endsWith('.vscode-cdn.net')) r.horsPrefixe.push(u.host); });
    page.on('pageerror', e => r.erreurs.push(String(e && e.message).slice(0, 200)));
    await page.goto(url.href, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForSelector('.monaco-workbench', { timeout: 60000 });
    await pause(attente);
    r.avant = await releve(page);
    const cap = (n) => process.env.CAPTURES ? page.screenshot({ path: path.join(process.env.CAPTURES, `${n}.png`) }).then(() => n) : null;
    r.capture = await cap(nomCapture);
    if (process.env.SIGNAL) {
      console.log(`ACTION ${process.env.SIGNAL}`);
      const f = `/signal/${process.env.SIGNAL}`;
      for (let i = 0; i < 240 && !fs.existsSync(f); i++) await pause(500);
      await pause(parseInt(process.env.APRES_SIGNAL_S || '15', 10) * 1000);
      r.apres = await releve(page);
      r.capture2 = await cap(`${nomCapture}-apres`);
    }
    if (process.env.CLIC_COMPLET) {
      const b = page.locator('.editor-actions .action-label[aria-label*="Ouvrir VS Code complet"], .title-actions .action-label[aria-label*="Ouvrir VS Code complet"]').first();
      await b.click({ timeout: 10000 });
      await page.waitForURL(u => u.searchParams.has('folder'), { timeout: 30000 });
      await page.waitForSelector('.monaco-workbench', { timeout: 60000 });
      await pause(10000);
      r.complet = await releve(page);
      r.capture3 = await cap(`${nomCapture}-complet`);
    }
  } catch (e) {
    r.fatal = String(e && e.message).slice(0, 300);
  } finally {
    await browser.close();
  }
  r.horsPrefixe = [...new Set(r.horsPrefixe)];
  console.log('RESULTAT ' + JSON.stringify(r));
})();
