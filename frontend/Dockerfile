# Build stage. The output is static files, identical for every platform, so
# build once on the runner's native platform instead of under QEMU for each
# target: npm under arm64 emulation dies with SIGILL and hangs the job.
FROM --platform=$BUILDPLATFORM node:22-alpine AS builder

WORKDIR /app

# Copy package files
COPY package*.json ./

# Install dependencies
RUN npm ci

# Copy source code
COPY . .

# Build the application
RUN npm run build

# Production stage
FROM nginx:alpine

# Copy built application from builder stage
COPY --from=builder /app/dist /usr/share/nginx/html

# Copy server configuration template
COPY default.conf.template /etc/nginx/templates/default.conf.template

# Set default API backend URL (can be overridden at runtime)
ENV API_BACKEND_URL=http://leggen-server:8000

# Expose port 80
EXPOSE 80

# Start nginx
CMD ["nginx", "-g", "daemon off;"]
