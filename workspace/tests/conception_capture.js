// conception_capture.js — l'écran de conversation d'un espace EN CONCEPTION, vu dans un vrai
// navigateur (chantier « claude-code-app-builder », I2), à travers une passerelle jetable.
//
//   PAGE_URL   http://<passerelle>:8080/ws/<uid>/_chat/
//   COOKIE     nom=valeur du cookie d'espace accepté par le faux forward_auth
//   LARGEUR    largeur de la fenêtre (390 par défaut)
//   CAPTURES   dossier où écrire la capture (facultatif)
//
// Rend une ligne « RESULTAT <json> » : texte affiché, scripts chargés, WebSockets ouverts,
// requêtes hors du préfixe, débordement horizontal, cibles tactiles < 44 px, erreurs.
'use strict';
const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const url = new URL(process.env.PAGE_URL);
  const largeur = parseInt(process.env.LARGEUR || '390', 10);
  const [nom, valeur] = String(process.env.COOKIE || '').split('=');
  const prefixe = url.pathname.replace(/_chat\/$/, '');
  const r = { texte: '', scripts: [], sockets: 0, horsPrefixe: [], erreurs: [], debordement: false, cibles: [] };
  const browser = await chromium.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const ctx = await browser.newContext({ viewport: { width: largeur, height: 800 } });
    await ctx.addCookies([{ name: nom, value: valeur, domain: url.hostname, path: prefixe }]);
    const page = await ctx.newPage();
    page.on('request', q => {
      const u = new URL(q.url());
      if (q.resourceType() === 'script') r.scripts.push(u.pathname);
      if (u.host !== url.host || !u.pathname.startsWith(prefixe)) r.horsPrefixe.push(q.url());
    });
    page.on('websocket', () => { r.sockets += 1; });
    page.on('pageerror', e => r.erreurs.push(String(e && e.message)));
    page.on('console', m => { if (m.type() === 'error') r.erreurs.push(m.text()); });
    const rep = await page.goto(url.href, { waitUntil: 'networkidle' });
    r.statut = rep ? rep.status() : 0;
    await page.waitForTimeout(1500);   // laisse à un éventuel script le temps d'ouvrir un WebSocket
    r.texte = (await page.innerText('body')).replace(/\s+/g, ' ').trim();
    r.lienEditeur = await page.getAttribute('a.btn', 'href');
    r.debordement = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    r.cibles = await page.evaluate(() => [...document.querySelectorAll('a, button')]
      .map(e => e.getBoundingClientRect()).filter(b => b.width > 0 && (b.width < 44 || b.height < 44))
      .map(b => `${Math.round(b.width)}x${Math.round(b.height)}`));
    if (process.env.CAPTURES) {
      r.capture = path.join(process.env.CAPTURES, `ecran-chat-conception-${largeur}.png`);
      await page.screenshot({ path: r.capture, fullPage: true });
    }
  } catch (e) {
    r.fatal = String(e && e.message);
  } finally {
    await browser.close();
  }
  console.log('RESULTAT ' + JSON.stringify(r));
})();
