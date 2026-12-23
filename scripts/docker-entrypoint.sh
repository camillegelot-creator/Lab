#!/bin/sh
set -e

flask --app app db upgrade
exec gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --access-logfile - 'app:create_app()'
