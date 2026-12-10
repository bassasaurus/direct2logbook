"""Account access shared by sign-in and protected web pages."""
def has_logbook_access(profile):
    from accounts.early_access import early_access_status
    early = early_access_status(profile.user_id) if profile else None
    return bool(profile and ((early and early['active']) or profile.free_access or profile.trial or
                            (profile.active and not profile.expired)))
