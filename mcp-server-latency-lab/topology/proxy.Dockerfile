# nginx + iproute2 so the compose command can apply tc netem delay.
FROM nginx:alpine
RUN apk add --no-cache iproute2
