from django.urls import path
from . import views  as owner_views
from django.views.generic.base import TemplateView
app_name = "owner"

urlpatterns = [

    path('register/',owner_views.owner_register, name='register'),
    path('activate/<uidb64>/<token>/', owner_views.activate, name='activate'),
    path('thanks/',
         TemplateView.as_view(
             template_name="owner/registration_complete.html"),
         name="registration-complete"),
    path('activation-complete/',
         TemplateView.as_view(
             template_name="owner/activation_complete.html"),
         name="activation-complete"),

]
