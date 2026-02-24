# Stage 1: Build the React application
FROM node:16 as builder

WORKDIR /app

# Copy package.json
COPY src/chatbot/package.json ./

# Clean install
RUN rm -rf node_modules build && npm install

# Copy the rest of the application source code
COPY src/chatbot/ .

# Build the application
RUN npm run build

# Stage 2: Serve the application with Nginx
FROM nginx:alpine

# Copy the built application from the builder stage
COPY --from=builder /app/build /usr/share/nginx/html

# Copy the Nginx configuration
COPY nginx.conf /etc/nginx/nginx.conf

# Expose port 80
EXPOSE 80
