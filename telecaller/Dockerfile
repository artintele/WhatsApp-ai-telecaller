# AI Telecaller (English + Hindi) — Node 20 runtime.
# No build step: plain ES modules served straight from server/.
FROM node:20-alpine

WORKDIR /app

# Install production deps first for layer caching.
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY server ./server
COPY public ./public

ENV NODE_ENV=production
EXPOSE 3000

CMD ["node", "server/index.js"]
