import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "guoxin_plat.settings")

app = Celery("guoxin_plat")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
