def save_signature(user, image):
    profile = user.profile
    profile.set_signature_image(image)
    profile.save(update_fields=['encrypted_signature'])
    return profile
