#!/bin/sh
cat > /usr/share/nginx/html/assets/env.js << JSEOF
window.__env = {
  clientId:   "${KEYCLOAK_CLIENT_ID}",
  realmUrl:   "https://${DOMAIN}/auth/realms/ssolab/protocol/openid-connect",
  apiUrl:     "https://${DOMAIN}/mon-app-api",
  storageUrl: "https://${DOMAIN}/storage-api",
  appUrl:     "https://${DOMAIN}/mon-app/"
};
JSEOF
