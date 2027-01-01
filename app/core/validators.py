"""Regole per le password con i messaggi in italiano."""
from django.contrib.auth.password_validation import MinimumLengthValidator


class ItalianMinimumLengthValidator(MinimumLengthValidator):
    """Django non ha ancora tradotto questo errore in italiano."""

    def get_error_message(self):
        return (
            "Questa password è troppo corta: servono almeno "
            f"{self.min_length} caratteri."
        )
