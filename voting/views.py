import json
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from .models import Category, Creator, Vote


def vote_page(request):
    categories = Category.objects.prefetch_related('creators').all()

    return render(request, 'voting/vote.html', {
        'categories': categories,
        'turnstile_site_key': settings.TURNSTILE_SITE_KEY,
    })


def verify_turnstile(token, remote_ip=None):
    data = {
        'secret': settings.TURNSTILE_SECRET_KEY,
        'response': token,
    }

    if remote_ip:
        data['remoteip'] = remote_ip

    request_data = urllib.parse.urlencode(data).encode()

    req = urllib.request.Request(
        'https://challenges.cloudflare.com/turnstile/v0/siteverify',
        data=request_data
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read())

        return result.get('success', False)

    except Exception:
        return False

@ratelimit(key='header:x-real-ip', rate='20/d', method='POST', block=True)
@ratelimit(key='header:x-real-ip', rate='5/h', method='POST', block=True)
@require_POST
def vote(request):
    token = request.POST.get('turnstile_token')

    if not token or not verify_turnstile(
        token,
        request.META.get('REMOTE_ADDR')
    ):
        return render(request, 'voting/vote.html', {
            'categories': Category.objects.prefetch_related('creators'),
            'turnstile_site_key': settings.TURNSTILE_SITE_KEY,
            'error_message': 'Please complete the security verification.',
        })

    if not request.session.session_key:
        request.session.create()

    ballot_key = request.session.session_key

    selections = []

    for category in Category.objects.all():
        creator_id = request.POST.get(f'category_{category.id}')

        if not creator_id:
            continue

        try:
            creator = category.creators.get(pk=creator_id)
        except (Creator.DoesNotExist, ValueError):
            return render(request, 'voting/vote.html', {
                'categories': Category.objects.prefetch_related('creators'),
                'turnstile_site_key': settings.TURNSTILE_SITE_KEY,
                'error_message': 'Invalid creator selection.',
            })

        selections.append((category, creator))

    if not selections:
        return render(request, 'voting/vote.html', {
            'categories': Category.objects.prefetch_related('creators'),
            'turnstile_site_key': settings.TURNSTILE_SITE_KEY,
            'error_message': 'Please select at least one creator.',
        })

    try:
        with transaction.atomic():
            Vote.objects.bulk_create([
                Vote(
                    category=category,
                    creator=creator,
                    ballot_key=ballot_key
                )
                for category, creator in selections
            ])

    except IntegrityError:
        messages.error(
            request,
            'You have already voted in one or more categories.'
        )
        return redirect('vote_page')

    messages.success(request, 'Your votes have been submitted!')
    return redirect('home')
