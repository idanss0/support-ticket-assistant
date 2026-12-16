FROM python:3.12-slim
WORKDIR /site
COPY . .
# Railway injects PORT; API_URL is set as a service variable (the backend's public URL)
CMD ["sh", "-c", "printf 'window.API_URL = \"%s\";\\n' \"${API_URL:-http://localhost:8000}\" > config.js && python -m http.server ${PORT:-5500}"]
