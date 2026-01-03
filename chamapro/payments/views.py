import json
from datetime import timedelta
from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import F
from .utils import MpesaGateWay
from .models import MpesaTransaction
from chama.models import Chama, Penalty

@login_required
def initiate_payment(request):
    if request.method == "POST":
        phone = request.POST.get('phone')
        amount = request.POST.get('amount')
        
        if not phone or not amount:
            return JsonResponse({'error': 'Phone and Amount are required'}, status=400)

        gateway = MpesaGateWay()
        response = gateway.stk_push(phone, amount, account_reference="Contribution")
        
        if response.get('ResponseCode') == '0':
            MpesaTransaction.objects.create(
                user=request.user,
                transaction_type='CONTRIBUTION',
                merchant_request_id=response.get('MerchantRequestID'),
                checkout_request_id=response.get('CheckoutRequestID'),
                amount=amount,
                phone_number=phone,
                status='PENDING'
            )
            return JsonResponse(response)
        else:
            return JsonResponse(response, status=400)
            
    return render(request, 'payments/initiate.html')

@login_required
def initiate_contribution(request, chama_id):
    chama = get_object_or_404(Chama, id=chama_id)
    
    # --- PENALTY CHECK LOGIC ---
    today = timezone.now().date()
    
    # 1. Check if user is late for MONTHLY contribution
    if chama.contribution_frequency == 'MONTHLY' and chama.contribution_day:
        # Construct due date for this month
        try:
            due_date = today.replace(day=chama.contribution_day)
        except ValueError:
            due_date = today.replace(day=28) # Fallback for short months
            
        cutoff_date = due_date + timedelta(days=chama.penalty_grace_period)
        
        # If today is past the cutoff (Grace period over)
        if today > cutoff_date:
            # Check if they have paid for this month
            has_paid = MpesaTransaction.objects.filter(
                user=request.user,
                chama=chama,
                transaction_type='CONTRIBUTION',
                status='SUCCESS',
                transaction_date__month=today.month,
                transaction_date__year=today.year
            ).exists()
            
            if not has_paid:
                # Create penalty if it doesn't exist yet
                reason = f"Late Contribution: {today.strftime('%B %Y')}"
                Penalty.objects.get_or_create(
                    user=request.user,
                    chama=chama,
                    reason=reason,
                    defaults={'amount': chama.penalty_amount}
                )

    # 2. Calculate Total Due (Contribution + Unpaid Penalties)
    unpaid_penalties = Penalty.objects.filter(user=request.user, chama=chama, is_paid=False)
    penalty_total = sum(p.amount for p in unpaid_penalties)
    
    suggested_amount = chama.monthly_contribution + penalty_total
    
    # Allow pre-filling amount from query params (e.g. ?amount=500)
    initial_amount = request.GET.get('amount', suggested_amount)
    
    if request.method == "POST":
        phone = request.POST.get('phone')
        amount = request.POST.get('amount')
        
        if not phone or not amount:
            return render(request, 'payments/contribution_form.html', {'chama': chama, 'error': 'Phone and Amount are required', 'initial_amount': initial_amount, 'penalties': unpaid_penalties, 'penalty_total': penalty_total})

        gateway = MpesaGateWay()
        # Use Chama Name as reference (truncated to 12 chars for API limits)
        account_ref = chama.name[:12].replace(" ", "")
        response = gateway.stk_push(phone, amount, account_reference=account_ref)
        
        if response.get('ResponseCode') == '0':
            MpesaTransaction.objects.create(
                user=request.user,
                chama=chama,
                transaction_type='CONTRIBUTION',
                merchant_request_id=response.get('MerchantRequestID'),
                checkout_request_id=response.get('CheckoutRequestID'),
                amount=amount,
                phone_number=phone,
                status='PENDING'
            )
            return redirect('chama:chama_detail', slug=chama.slug, pk=chama.id)
        else:
            return render(request, 'payments/contribution_form.html', {'chama': chama, 'error': response.get('ResponseDescription', 'Payment Failed'), 'initial_amount': amount, 'penalties': unpaid_penalties, 'penalty_total': penalty_total})
            
    return render(request, 'payments/contribution_form.html', {'chama': chama, 'initial_amount': initial_amount, 'penalties': unpaid_penalties, 'penalty_total': penalty_total})

@csrf_exempt
@require_POST
def mpesa_callback(request):
    data = json.loads(request.body)
    stk_callback = data.get('Body', {}).get('stkCallback', {})
    
    checkout_request_id = stk_callback.get('CheckoutRequestID')
    result_code = stk_callback.get('ResultCode')
    
    try:
        transaction = MpesaTransaction.objects.get(checkout_request_id=checkout_request_id)
        if result_code == 0:
            transaction.status = 'SUCCESS'
            items = stk_callback.get('CallbackMetadata', {}).get('Item', [])
            for item in items:
                if item.get('Name') == 'MpesaReceiptNumber':
                    transaction.receipt_number = item.get('Value')
            
            # --- AUTO-CLEAR PENALTIES ---
            # If payment is successful, check if we can clear penalties
            if transaction.chama and transaction.user:
                # Update Chama Total Balance
                Chama.objects.filter(id=transaction.chama.id).update(
                    total_balance=F('total_balance') + transaction.amount
                )
                
                unpaid_penalties = Penalty.objects.filter(user=transaction.user, chama=transaction.chama, is_paid=False)
                for penalty in unpaid_penalties:
                    # Simple logic: If they paid enough, assume they cleared the penalty
                    penalty.is_paid = True
                    penalty.paid_at = timezone.now()
                    penalty.save()
        else:
            transaction.status = 'FAILED'
        transaction.save()
    except MpesaTransaction.DoesNotExist:
        pass
    
    return JsonResponse({'status': 'ok'})

def home_view(request):
    """Temporary home view for payments app"""
    return HttpResponse("""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Payments - ChamaPro</title>
            <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
        </head>
        <body>
            <div class="container mt-5">
                <h1>Payments Module</h1>
                <p>This page will show payment features. Coming soon!</p>
                <a href="/" class="btn btn-primary">Back to Home</a>
            </div>
        </body>
        </html>
    """)

def contributions_view(request):
    """Contributions page"""
    return HttpResponse("Contributions page - Coming soon")

def loans_view(request):
    """Loans page"""
    return HttpResponse("Loans page - Coming soon")

def transactions_view(request):
    """Transactions page"""
    return HttpResponse("Transactions page - Coming soon")