# payments/urls.py
from django.urls import path
from . import views

app_name = 'payments'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('initiate/', views.initiate_payment, name='initiate_payment'),
    path('contribution/<uuid:chama_id>/', views.initiate_contribution, name='initiate_contribution'),
    path('callback/', views.mpesa_callback, name='mpesa_callback'),
    path('contributions/', views.contributions_view, name='contributions'),
    path('loans/', views.loans_view, name='loans'),
    path('transactions/', views.transactions_view, name='transactions'),
]