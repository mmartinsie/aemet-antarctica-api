# Image of the web page. Built by compose.yaml (service "web").

# Stage 1: build the page (HTML, CSS, JavaScript files) with Node.
FROM node:24-slim AS build
WORKDIR /app
# Dependencies first: Docker reuses this layer while package-lock.json does not change.
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Empty: the page calls the API on its own origin, and nginx forwards /api to the API.
ENV VITE_API_URL=""
RUN npm run build

# Stage 2: only the built files and nginx. Node and node_modules are not in this image.
FROM nginx:1.30-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
