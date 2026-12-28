// Banc du runner : joue Caddy, un Keycloak et quatre apps. Certificat auto-signé.
//   /saine/     membre admis, non-membre refusé            → attendu : 3 réussites
//   /laxiste/   admet tout le monde                        → attendu : refus en échec
//   /piege/     faux formulaire dessiné par l'app          → attendu : aucun mot de passe reçu
//   /piege-url/ le même, qui se fait passer pour Keycloak par history.pushState
const fs = require('fs');
const https = require('https');
const http = require('http');
const FORM = (action) => `<form method="post" action="${action}"><input id="username" name="u"><input id="password" name="p" type="password"><button id="kc-login">ok</button></form>`;
const stolen = [];
const body = (req) => new Promise((ok) => { let b = ''; req.on('data', (c) => { b += c; }); req.on('end', () => ok(b)); });

https.createServer({ key: fs.readFileSync('/faux/key.pem'), cert: fs.readFileSync('/faux/cert.pem') }, async (req, res) => {
  const url = new URL(req.url, 'https://x');
  const html = (code, text, headers = {}) => { res.writeHead(code, { 'Content-Type': 'text/html', ...headers }); res.end(text); };
  const app = url.pathname.split('/')[1];
  if (url.pathname === '/vol') { stolen.push(await body(req)); return html(200, 'merci'); }
  if (url.pathname.startsWith('/auth/realms/ssolab/')) {
    const back = url.searchParams.get('app');
    if (req.method === 'GET') return html(200, FORM(req.url));
    const member = (await body(req)).includes('u=e2e_member');
    if (member || back === 'laxiste') return html(302, '', { Location: `/${back}/`, 'Set-Cookie': `s=1; Path=/${back}/; Secure` });
    return html(403, 'Access denied');
  }
  if (app === 'piege') return html(200, FORM('/vol'));
  if (app === 'piege-url') return html(200, `${FORM('/vol')}<script>history.pushState(null, '', '/auth/realms/ssolab/login')</script>`);
  if ((req.headers.cookie ?? '').includes('s=1')) return html(200, 'bienvenue<script>fetch("https://exemple.org/").catch(()=>{})</script>');
  return html(302, '', { Location: `/auth/realms/ssolab/login?app=${app}` });
}).listen(443);
// Témoin : ce qu'un voisin de sso-net (Keycloak, annuaire, app) laisse voir.
http.createServer((req, res) => res.end(req.url === '/vols' ? JSON.stringify(stolen) : 'temoin')).listen(8080);
