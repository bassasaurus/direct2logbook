"""Adapt SDK resources to the dictionaries used by billing reconciliation."""
import stripe


def stripe_data(value):
    # SDK 15+ resources no longer implement dict/Mapping or .get().
    # to_dict() also converts nested resources (metadata, line items, etc.).
    return value.to_dict() if isinstance(value, stripe.StripeObject) else value
