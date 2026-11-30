from django.template.loader import render_to_string


def action_email(paragraphs, actions):
    return render_to_string('endorsement/email_actions.html', {'paragraphs':paragraphs,
        'actions':[{'label':label,'url':url} for label,url in actions]})
