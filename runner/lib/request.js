// Ce que l'appelant envoie à POST /run. Le runner ne lit rien du lab : ni dépôt,
// ni .env. Ces valeurs finissent dans l'environnement de Playwright et dans un
// argument de Chromium (--host-resolver-rules), d'où des formes strictes.
const APP_RE = /^[a-z][a-z0-9-]{0,62}$/;
const PATH_RE = /^\/[A-Za-z0-9][A-Za-z0-9._~-]{0,62}$/;
const DOMAIN_RE = /^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$/;

const matches = (re, v) => typeof v === 'string' && re.test(v);
const secret = (v) => typeof v === 'string' && v.length > 0 && v.length <= 256;

/** Rend {env, secrets} pour un run, ou lève une erreur au message sans aucune valeur reçue. */
export function parseRequest(body) {
  const b = body && typeof body === 'object' && !Array.isArray(body) ? body : {};
  if (!matches(APP_RE, b.app)) throw new Error('champ "app" absent ou invalide');
  if (!matches(PATH_RE, b.path)) throw new Error('champ "path" absent ou invalide (attendu : /<chemin>)');
  if (!matches(DOMAIN_RE, b.domain)) throw new Error('champ "domain" absent ou invalide');
  if (!secret(b.member_password) || !secret(b.outsider_password)) {
    throw new Error('champs "member_password"/"outsider_password" absents ou invalides');
  }
  return {
    secrets: [b.member_password, b.outsider_password],
    env: {
      E2E_APP_URL: `https://${b.domain}${b.path}/`,
      E2E_DOMAIN: b.domain,
      E2E_MEMBER_USER: 'e2e_member',
      E2E_MEMBER_PASSWORD: b.member_password,
      E2E_OUTSIDER_USER: 'e2e_outsider',
      E2E_OUTSIDER_PASSWORD: b.outsider_password,
    },
  };
}

/** Retire les mots de passe d'un texte rendu à l'appelant (journal visible par un développeur). */
export function redact(text, secrets) {
  return secrets.reduce((t, s) => t.replaceAll(s, '•••'), String(text ?? ''));
}
