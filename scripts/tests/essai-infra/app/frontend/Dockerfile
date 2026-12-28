FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
COPY nginx-entrypoint.sh /docker-entrypoint.d/90-env.sh
RUN chmod +x /docker-entrypoint.d/90-env.sh && mkdir -p /usr/share/nginx/html/assets
