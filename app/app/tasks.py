from celery import shared_task
from django.core.mail import EmailMessage, EmailMultiAlternatives
from core import forms
@shared_task
def send_html_email(subject, message, from_email, recipient_list,
                    reply_to=None):
    """
    Sends an HTML email asynchronously.
    """
    from_email = from_email or 'your_default_email@example.com'
    email = EmailMultiAlternatives(
        subject, message, from_email, recipient_list,
        reply_to=reply_to or None,
    )
    email.attach_alternative(message, "text/html")  # Set the content type to HTML
    email.send()

@shared_task
def send_reset_email_async(subject_template_name, email_template_name,
                           context, from_email, to_email,html_email_template_name=None):

    # Use Django's original implementation
    forms.MyPasswordResetForm.send_mail(
        None,  # self, not used when calling unbound
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name,
    )