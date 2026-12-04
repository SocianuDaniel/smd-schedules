from django.contrib import admin

from .models import Company, StaffMember, WorkShift


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ["name", "plan", "owner"]
    list_filter = ["plan"]


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ["full_name", "company", "is_active"]
    list_filter = ["is_active", "company"]


@admin.register(WorkShift)
class WorkShiftAdmin(admin.ModelAdmin):
    list_display = ["staff", "location", "start_at", "end_at"]
    list_filter = ["company"]
