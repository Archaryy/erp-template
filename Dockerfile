FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# First only the lists: as long as they don't change, Docker reuses this slow step.
COPY requirements.txt requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt

COPY . .

# The app never runs as root, and may only write in /data (uploads).
RUN useradd --create-home erp && mkdir -p /data/media && chown -R erp:erp /data
ENV DJANGO_DEBUG=0 DJANGO_MEDIA_ROOT=/data/media

# A throwaway key: settings.py wants one, but it is not kept in the image.
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(60))')" DJANGO_ALLOWED_HOSTS=build \
    python manage.py collectstatic --noinput

USER erp
EXPOSE 8000

# Every start brings the database and the roles up to date. seed_roles keeps what admins changed.
# One process with threads: the hourly limit of the public enquiry form is counted per process.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py seed_roles && if [ \"$DJANGO_DEMO\" = 1 ]; then python manage.py reset_demo --first-time; fi && exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 1 --threads 8 --access-logfile -"]
