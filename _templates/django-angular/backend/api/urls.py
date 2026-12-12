from django.urls import path
from . import lab_ai
from .views import MeView

urlpatterns = [
    path('me/',          MeView.as_view()),
    # État de l'IA du lab pour l'utilisateur (contrat modal-ia I3 v7). Sans
    # backend/lab-ai.json (IA non déclarée), répond 403 ai_not_allowed sans appeler oauth-hub.
    path('ai-status/',   lab_ai.status_view),
]
