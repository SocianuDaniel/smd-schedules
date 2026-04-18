from django.urls import path
from . import views
from django.views.generic.base import TemplateView
app_name = "location"

urlpatterns = [
    path('', views.LocationDashboard.as_view(),
         name="dash"),
    path('add/', views.CreateLocation.as_view(), name="add"),
    path('edit/<slug:slug>/', views.UpdateLocation.as_view(), name="edit"),
    path('delete/<slug:slug>/', views.DeleteLocation.as_view(), name="delete"),
    path("<slug:slug>/images/", views.LocationImagesUpdateView.as_view(), name="images-update"),


]
