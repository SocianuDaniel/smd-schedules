from django.urls import path

from . import consultant_views, views

app_name = "scheduling"

urlpatterns = [
    path("", views.week, name="week"),
    path("day/", views.day, name="day"),
    path("day/hours/", views.day_hours, name="day-hours"),
    path("day/print/", views.day_print, name="day-print"),
    path("day/save/", views.day_save, name="day-save"),
    path("day/template/save/", views.template_save, name="template-save"),
    path(
        "day/template/delete/", views.template_delete,
        name="template-delete",
    ),
    path("shift/add/", views.shift_create, name="shift-add"),
    path("shift/<int:pk>/edit/", views.shift_edit, name="shift-edit"),
    path("shift/<int:pk>/delete/", views.shift_delete, name="shift-delete"),
    path("me/swaps/", views.my_swaps, name="my-swaps"),
    path("me/swaps/new/", views.my_swap_new, name="my-swap-new"),
    path(
        "me/swaps/<int:pk>/respond/", views.my_swap_respond,
        name="my-swap-respond",
    ),
    path(
        "me/swaps/<int:pk>/cancel/", views.my_swap_cancel,
        name="my-swap-cancel",
    ),
    path("swaps/", views.swaps_list, name="swaps"),
    path("swaps/<int:pk>/decide/", views.swap_decide, name="swap-decide"),
    path("tasks/", views.task_list, name="tasks"),
    path("tasks/<int:pk>/edit/", views.task_edit, name="task-edit"),
    path("tasks/<int:pk>/delete/", views.task_delete, name="task-delete"),
    path("off/", views.day_off, name="day-off"),
    path("copy-week/", views.copy_week, name="copy-week"),
    path("me/", views.me, name="me"),
    path("me/profile/", views.my_profile, name="my-profile"),
    path("day/confirm/", views.day_confirm, name="day-confirm"),
    path("day/reopen/", views.day_reopen, name="day-reopen"),
    path("week/confirm/", views.week_confirm, name="week-confirm"),
    path("week/reopen/", views.week_reopen, name="week-reopen"),
    path("log/", views.schedule_log, name="schedule-log"),
    path("stats/", views.staff_stats, name="stats"),
    path("me/team/", views.my_team, name="my-team"),
    path("settings/", views.company_settings, name="settings"),
    path("consulente/", consultant_views.manage, name="consultant"),
    path("consulente/<int:pk>/revoca/", consultant_views.revoke,
         name="consultant-revoke"),
    path("consulente/aziende/", consultant_views.home,
         name="consultant-home"),
    path("consulente/aziende/<int:company_id>/", consultant_views.hours,
         name="consultant-hours"),
    path("timbrature/", views.clock_in, name="clock-in"),
    path("piano/", views.plan_page, name="plan"),
    path("piano/prova/", views.plan_trial, name="plan-trial"),
    path("me/requests/new/", views.my_request_new, name="my-request-new"),
    path(
        "me/requests/<int:pk>/cancel/", views.my_request_cancel,
        name="my-request-cancel",
    ),
    path(
        "reassign/<int:pk>/done/", views.reassign_done, name="reassign-done"
    ),
    path("requests/", views.requests_list, name="requests"),
    path("requests/add/", views.request_add, name="request-add"),
    path("notifications/", views.notification_list, name="notifications"),
    path(
        "notifications/read-all/", views.notification_read_all,
        name="notifications-read-all",
    ),
    path(
        "notifications/<int:pk>/go/", views.notification_go,
        name="notification-go",
    ),
    path(
        "requests/<int:pk>/decide/", views.request_decide,
        name="request-decide",
    ),
    path(
        "staff/<int:pk>/balance/", views.staff_balance,
        name="staff-balance",
    ),
    path("staff/", views.staff_list, name="staff-list"),
    path(
        "staff/balances/renew/", views.balances_renew,
        name="balances-renew",
    ),
    path("staff/<int:pk>/invite/", views.staff_invite, name="staff-invite"),
    path("staff/add/", views.staff_create, name="staff-add"),
    path("staff/<int:pk>/edit/", views.staff_edit, name="staff-edit"),
    path(
        "staff/<int:pk>/contracts/", views.staff_contracts,
        name="staff-contracts",
    ),
    path(
        "staff/<int:pk>/contracts/<int:contract_pk>/edit/",
        views.staff_contracts, name="contract-edit",
    ),
    path(
        "staff/<int:pk>/contracts/<int:contract_pk>/delete/",
        views.contract_delete, name="contract-delete",
    ),
]
