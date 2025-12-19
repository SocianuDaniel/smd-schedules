from django.urls import path
from django.views.generic.base import TemplateView

from . import views as auth_views

app_name = "smd-dash"

urlpatterns = [
    path('', auth_views.dashboard, name='dash'),
    path('login/', auth_views.MyLoginView.as_view(), name='user-login'),
    path('logout/', auth_views.MyLogoutView.as_view(), name='user-logout'),
    path('password-reset/', auth_views.MyPasswordResetView.as_view(), name='user-password-reset'),
    path('activate/<uidb64>/<token>/', auth_views.activate, name='activate'),
    path('activation-complete/', TemplateView.as_view(
        template_name="dash/registration/activation_complete.html"),
         name="activation-complete"),
    # path('password-reset-done/', auth_views.MyPasswordResetDoneView.as_view(), name='user-password-reset-done'),
    # path('password-reset-confirm/<uidb64>/<token>/',
    #      auth_views.MyPasswordResetConfirmView.as_view(),
    #      name='user-password-reset-confirm'
    #      ),
    # path('password-reset-complete/', auth_views.MyPasswordResetCompleteView.as_view(), name='user-password-reset-complete'),
    # path('change-password/', auth_views.MyPasswordChangeView.as_view(), name='user-change-password'),
    # path('change-password-done/', auth_views.MyPasswordChangeDoneView.as_view(), name='user-change-password-done'),
    # path('address/<int:pk>/', auth_views.UpdateContactInfoView.as_view(), name='address-edit'),
    # path('profile-edit/<int:pk>/', auth_views.UpdateProfileInfoView.as_view(), name='profile-edit'),
]
