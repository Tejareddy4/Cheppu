# Dev-only image with hot reload. Used by the `dev` profile in docker-compose.yml.
FROM node:20-slim
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm install

# Copy only what the dev server needs; src/ is bind-mounted over this in compose.
COPY index.html vite.config.js ./
COPY src ./src

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
