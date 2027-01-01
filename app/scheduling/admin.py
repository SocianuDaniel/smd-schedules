from django.contrib import admin

from .models import Company, StaffMember, WorkShift


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = [
        "name", "plan", "plan_until", "trial_used", "clock_in_extra",
        "clock_in_enabled", "owner",
    ]
    list_filter = ["plan", "trial_used", "clock_in_extra"]
    search_fields = ["name"]

    def save_model(self, request, obj, form, change):
        # Un piano o una scadenza nuovi ripartono dagli avvisi da zero.
        if {"plan", "plan_until"} & set(form.changed_data):
            obj.plan_warned = 0
        super().save_model(request, obj, form, change)


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ["full_name", "company", "is_active"]
    list_filter = ["is_active", "company"]


@admin.register(WorkShift)
class WorkShiftAdmin(admin.ModelAdmin):
    list_display = ["staff", "location", "start_at", "end_at"]
    list_filter = ["company"]
