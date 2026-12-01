from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = 'payments'

    def ready(self):
        import stripe

        # Preserve the account-default API used by SDK 5. Do not silently opt
        # existing subscriptions into the newer SDK's pinned billing API.
        stripe.api_version = None
        from . import signals  # noqa: F401
