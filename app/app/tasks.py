from celery import shared_task
from django.core.mail import EmailMessage, EmailMultiAlternatives

@shared_task
def send_html_email(subject, message, from_email, recipient_list):
    """
    Sends an HTML email asynchronously.
    """
    from_email = from_email or 'your_default_email@example.com'
    email = EmailMultiAlternatives(subject,message, from_email, recipient_list)
    email.attach_alternative(message, "text/html")  # Set the content type to HTML
    email.send()
