from django.urls import path

from . import views

app_name = "support"

urlpatterns = [
    path("", views.ticket_list, name="list"),
    path("nuovo/", views.ticket_new, name="new"),
    path("<int:pk>/", views.ticket_detail, name="detail"),
    path("<int:pk>/chiudi/", views.ticket_close, name="close"),
    path("<int:pk>/riapri/", views.ticket_reopen, name="reopen"),
]
