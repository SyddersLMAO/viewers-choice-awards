from django.contrib import admin
from django.db.models import Count
from requests import request

from .models import Category, Creator, Vote


class CreatorInline(admin.TabularInline):
    model = Creator
    extra = 4
    fields = ('name', 'description', 'avatar', 'vote_count')
    readonly_fields = ('vote_count',)

    @admin.display(description='Votes')
    def vote_count(self, obj):
        return obj.votes_count

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            votes_count=Count('vote')
        )


class CategoryAdmin(admin.ModelAdmin):
    fieldsets = [
        (None, {'fields': ['name', 'description']}),
    ]
    inlines = [CreatorInline]


@admin.register(Creator)
class CreatorAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'vote_count')
    list_filter = ('category',)
    search_fields = ('name',)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            votes_count=Count('vote')
        )

    @admin.display(description='Votes', ordering='votes_count')
    def vote_count(self, obj):
        return obj.votes_count


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    fieldsets = [
        (None, {'fields': ['name', 'description']}),
    ]
    inlines = [CreatorInline]


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    list_display = ('creator', 'category', 'ballot_key')
    list_filter = ('category',)
    search_fields = ('creator__name',)
