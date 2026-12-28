# Seul endroit du lab où Chromium est installé pour les tests (jamais dans
# l'image d'une app — cf. contrainte 2 vCPU/16 Go, CLAUDE.md). Image officielle
# Playwright : Node + navigateurs déjà installés, aucun `playwright install`.
# La version de l'image et celle de package.json bougent ENSEMBLE.
FROM mcr.microsoft.com/playwright:v1.65.2-noble

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY playwright.config.ts server.js relay.js parcours.js parcours.config.ts parcours-connexion.ts ./
COPY lib ./lib

# Le code reste à root : le processus ne peut pas se réécrire.
USER pwuser
EXPOSE 4300
CMD ["node", "server.js"]
