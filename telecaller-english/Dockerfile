FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# All app modules: app.py + sarvam.py, store.py, notify.py, phone.py
COPY *.py ./

# The app reads PORT from the environment (set by the host) and binds 0.0.0.0.
CMD ["python", "app.py"]
