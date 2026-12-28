import net from 'node:net';

// Seul lien entre le navigateur (réseau fermé) et le lab. Deux passages TCP aux
// destinations fixes ; rien de ce qui passe n'est lu, modifié ni journalisé.
//   :4300 → navigateur:4300   les appels du moteur vers l'API du runner
//   :8443 → caddy:443         les pages du lab, vues par le navigateur
// Noms sans ambiguïté : « lab-runner » est, sur sso-net, l'alias de CE conteneur.
const PASSAGES = [
  { port: 4300, host: 'navigateur', to: 4300 },
  { port: 8443, host: 'caddy', to: 443 },
];

// Relais d'un parcours d'essai (scripts/app-preview-e2e.sh) : le passage vers Caddy seul.
if (process.env.RELAIS_WEB_SEUL === '1') PASSAGES.splice(0, 1);

for (const { port, host, to } of PASSAGES) {
  net.createServer({ allowHalfOpen: true }, (client) => {
    const target = net.connect({ host, port: to, allowHalfOpen: true });
    const close = () => { client.destroy(); target.destroy(); };
    client.on('error', close);
    target.on('error', (err) => { console.error(`${host}:${to} : ${err.code}`); close(); });
    client.pipe(target);
    target.pipe(client);
  }).listen(port, () => console.log(`relais :${port} → ${host}:${to}`));
}
