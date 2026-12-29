from django.urls import path
from . import views
app_name = "home"
urlpatterns = [
    path('', views.home, name='home'),
    path('demo/', views.demo, name='demo'),
    path('robots.txt', views.robots_txt, name='robots'),
    path('sitemap.xml', views.sitemap_xml, name='sitemap'),
    path('chi-siamo/', views.about, name='about'),
    path('privacy/', views.privacy, name='privacy'),
    path('cookie/', views.cookies, name='cookies'),
    path('ajax/load_provincie/', views.load_provincie, name='ajax_load_provincie'),
    path('ajax/load_comuni/', views.load_comune, name='ajax_load_comuni'),
    path('ajax/load_caps/', views.load_cap, name='ajax_load_caps'),
]
