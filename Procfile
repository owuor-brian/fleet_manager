release: python manage.py migrate --noinput
web: gunicorn fleet.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 60
worker: python manage.py run_worker
