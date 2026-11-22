
from collections import Counter, defaultdict
from itertools import combinations
import unicodedata

from django.contrib import admin
from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from rapidfuzz import fuzz

from .models import Category, Nomination


TOP_PEOPLE_PER_CATEGORY = 4
GROUP_MATCH_THRESHOLD = 75


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'nomination_count',
        'is_active',
        'created_at',
    )
    list_filter = ('is_active',)
    search_fields = ('name',)
    ordering = ('name',)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        return queryset.annotate(
            total_nominations=Count('nominations')
        )

    @admin.display(description='Nominations', ordering='total_nominations')
    def nomination_count(self, obj):
        return obj.total_nominations


def normalise_name(name):
    name = unicodedata.normalize('NFKC', name).casefold()
    return ''.join(character for character in name if character.isalnum())


@admin.register(Nomination)
class NominationAdmin(admin.ModelAdmin):
    list_display = (
        'nominee_name',
        'category',
        'submitter_email',
        'submitted_at',
    )
    list_filter = (
        'category',
        'submitted_at',
    )
    search_fields = (
        'nominee_name',
        'submitter_email',
    )
    readonly_fields = ('submitted_at',)
    date_hierarchy = 'submitted_at'
    ordering = ('-submitted_at',)
    list_per_page = 50

    actions = ('export_nomination_analysis',)

    @admin.action(description='Export selected nominations to Excel')
    def export_nomination_analysis(self, request, queryset):
        return self.create_analysis_workbook(queryset)

    def create_analysis_workbook(self, queryset):
        nominations = list(
            queryset.select_related('category').order_by(
                'category__name',
                'nominee_name',
            )
        )

        workbook = Workbook()

        totals_sheet = workbook.active
        totals_sheet.title = 'Category Totals'

        similar_sheet = workbook.create_sheet('Similar Names')
        groups_sheet = workbook.create_sheet('Potential Groups')
        rankings_sheet = workbook.create_sheet('Category Rankings')
        all_sheet = workbook.create_sheet('All Nominations')

        grouped = defaultdict(lambda: {
            'count': 0,
            'names': Counter(),
        })

        creators = defaultdict(lambda: {
            'count': 0,
            'categories': set(),
            'names': Counter(),
            'category_counts': Counter(),
        })

        for nomination in nominations:
            display_name = nomination.nominee_name.strip()
            key = normalise_name(display_name)
            category = nomination.category.name

            grouped[(category, key)]['count'] += 1
            grouped[(category, key)]['names'][display_name] += 1

            creators[key]['count'] += 1
            creators[key]['categories'].add(category)
            creators[key]['names'][display_name] += 1
            creators[key]['category_counts'][category] += 1

        creator_names = {
            key: data['names'].most_common(1)[0][0]
            for key, data in creators.items()
            if key and data['names']
        }

        potential_matches = defaultdict(set)
        match_rows = []

        for key1, key2 in combinations(creator_names, 2):
            if min(len(key1), len(key2)) < 4:
                continue

            name1 = creator_names[key1]
            name2 = creator_names[key2]

            weighted_score = fuzz.WRatio(key1, key2)
            character_score = fuzz.ratio(key1, key2)
            partial_score = fuzz.partial_ratio(key1, key2)

            if weighted_score < 65:
                continue

            if weighted_score >= 85:
                match_type = 'Strong candidate'
            elif weighted_score >= GROUP_MATCH_THRESHOLD:
                match_type = 'Possible match'
            else:
                match_type = 'Weak candidate'

            potential_matches[key1].add(name2)
            potential_matches[key2].add(name1)

            match_rows.append((
                weighted_score,
                name1,
                name2,
                character_score,
                partial_score,
                creators[key1]['count'],
                creators[key2]['count'],
                ', '.join(sorted(creators[key1]['categories'])),
                ', '.join(sorted(creators[key2]['categories'])),
                match_type,
            ))

        adjacency = defaultdict(set)

        for row in match_rows:
            score, name1, name2 = row[:3]

            if score < GROUP_MATCH_THRESHOLD:
                continue

            key1 = normalise_name(name1)
            key2 = normalise_name(name2)

            adjacency[key1].add(key2)
            adjacency[key2].add(key1)

        groups = []
        visited = set()

        for key in adjacency:
            if key in visited:
                continue

            stack = [key]
            group = set()

            while stack:
                current = stack.pop()

                if current in visited:
                    continue

                visited.add(current)
                group.add(current)
                stack.extend(adjacency[current] - visited)

            if len(group) >= 2:
                total = sum(
                    creators[member]['count']
                    for member in group
                )

                groups.append((group, total))

        groups.sort(key=lambda item: item[1], reverse=True)

        grouped_keys = set()

        for group, total in groups:
            grouped_keys.update(group)

        identity_groups = [group for group, total in groups]

        for key in creator_names:
            if key not in grouped_keys:
                identity_groups.append({key})

        totals_sheet.append([
            'Category',
            'Creator',
            'Nominations',
            'Name Variations',
            'Potential Matches',
        ])

        for (category, key), data in sorted(
            grouped.items(),
            key=lambda item: (
                item[0][0].casefold(),
                -item[1]['count'],
            ),
        ):
            names = sorted(data['names'], key=str.casefold)
            creator = data['names'].most_common(1)[0][0]

            matches = sorted(
                potential_matches.get(key, set()),
                key=str.casefold,
            )

            totals_sheet.append([
                category,
                creator,
                data['count'],
                ', '.join(names),
                ', '.join(matches),
            ])

        similar_sheet.append([
            'Name 1',
            'Name 2',
            'Fuzzy Score (not probability)',
            'Character Similarity',
            'Partial Similarity',
            'Nominations 1',
            'Nominations 2',
            'Categories 1',
            'Categories 2',
            'Match Type',
        ])

        for row in sorted(match_rows, key=lambda row: row[0], reverse=True):
            similar_sheet.append([
                row[1],
                row[2],
                row[0] / 100,
                row[3] / 100,
                row[4] / 100,
                row[5],
                row[6],
                row[7],
                row[8],
                row[9],
            ])

        for row in similar_sheet.iter_rows(min_row=2):
            for cell in row[2:5]:
                cell.number_format = '0.0%'

            score = row[2].value * 100

            if score >= 85:
                fill = PatternFill(fill_type='solid', fgColor='C6EFCE')
            elif score >= GROUP_MATCH_THRESHOLD:
                fill = PatternFill(fill_type='solid', fgColor='FFEB9C')
            else:
                fill = PatternFill(fill_type='solid', fgColor='FCE4D6')

            for cell in row:
                cell.fill = fill

        groups_sheet.append([
            'Group',
            'Creator Names',
            'Total Nominations',
            'Nominations by Category',
        ])

        for index, (group, total) in enumerate(groups, start=1):
            names = sorted(
                [creator_names[key] for key in group],
                key=str.casefold,
            )

            category_totals = Counter()

            for key in group:
                category_totals.update(
                    creators[key]['category_counts']
                )

            category_breakdown = ', '.join(
                f'{category}: {count}'
                for category, count in sorted(
                    category_totals.items(),
                    key=lambda item: item[0].casefold(),
                )
            )

            groups_sheet.append([
                f'Group {index}',
                ', '.join(names),
                total,
                category_breakdown,
            ])

        rankings_sheet.append([
            'Category',
            'Rank',
            'Creator / Group',
            'Names Included',
            'Nominations',
            'Selection',
        ])

        categories = sorted(
            {nomination.category.name for nomination in nominations},
            key=str.casefold,
        )

        for category in categories:
            category_results = []

            for group in identity_groups:
                category_count = sum(
                    creators[key]['category_counts'][category]
                    for key in group
                )

                if category_count == 0:
                    continue

                names = sorted(
                    [
                        creators[key]['names'].most_common(1)[0][0]
                        for key in group
                        if creators[key]['category_counts'][category] > 0
                    ],
                    key=str.casefold,
                )

                category_results.append({
                    'names': names,
                    'count': category_count,
                    'is_group': len(names) > 1,
                })

            category_results.sort(
                key=lambda item: (
                    -item['count'],
                    item['names'][0].casefold(),
                )
            )

            for rank, result in enumerate(category_results, start=1):
                name_label = (
                    f"Group: {' + '.join(result['names'])}"
                    if result['is_group']
                    else result['names'][0]
                )

                rankings_sheet.append([
                    category,
                    rank,
                    name_label,
                    ', '.join(result['names']),
                    result['count'],
                    'TOP 4' if rank <= TOP_PEOPLE_PER_CATEGORY else '',
                ])

                if rank <= TOP_PEOPLE_PER_CATEGORY:
                    for cell in rankings_sheet[rankings_sheet.max_row]:
                        cell.fill = PatternFill(
                            fill_type='solid',
                            fgColor='C6EFCE',
                        )

        all_sheet.append([
            'Creator Name',
            'Category',
            'Reason',
            'Submitted By',
            'Submitter Email',
            'Submitted At',
        ])

        for nomination in nominations:
            all_sheet.append([
                nomination.nominee_name,
                nomination.category.name,
                nomination.reason,
                nomination.submitted_by,
                nomination.submitter_email,
                nomination.submitted_at.strftime('%Y-%m-%d %H:%M:%S'),
            ])

        header_fill = PatternFill(
            fill_type='solid',
            fgColor='242424',
        )

        header_font = Font(
            bold=True,
            color='FFFFFF',
        )

        for sheet in workbook.worksheets:
            sheet.freeze_panes = 'A2'
            sheet.auto_filter.ref = sheet.dimensions

            for cell in sheet[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(
                    vertical='center',
                    wrap_text=True,
                )

            for column in sheet.columns:
                column_letter = get_column_letter(column[0].column)

                max_length = max(
                    len(str(cell.value or ''))
                    for cell in column
                )

                sheet.column_dimensions[column_letter].width = min(
                    max(max_length + 2, 14),
                    60,
                )

        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        response['Content-Disposition'] = (
            f'attachment; filename="nomination-analysis-{timezone.now():%Y%m%d-%H%M%S}.xlsx"'
        )

        workbook.save(response)

        return response
