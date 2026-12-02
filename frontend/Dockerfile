FROM node:20-slim

WORKDIR /app
COPY package.json ./
RUN npm install
COPY . .

ENV PORT=3000
CMD ["sh", "-c", "npm run dev -- --hostname 0.0.0.0 --port ${PORT}"]

