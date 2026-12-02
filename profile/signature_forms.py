from django import forms
from django.templatetags.static import static
from profile.models import Profile
from endorsement.strokes import validate_strokes
from signature_pad import SignaturePadWidget


class StrokeSignatureWidget(SignaturePadWidget):
    class Media:
        extend = False
        js = ('https://cdn.jsdelivr.net/npm/signature_pad@5.0.4/dist/signature_pad.umd.min.js',
              static('js/signature_strokes.js') + '?v=responsive-4')
        css = {'all': ('signature_pad/css/signature_pad_widget.css',)}


class SignatureForm(forms.ModelForm):
    signature = forms.CharField(required=False, widget=StrokeSignatureWidget(
        dotSize=2.5, minWidth=1.0, maxWidth=4.0,
        backgroundColor='rgb(255, 255, 255)', penColor='rgb(0, 0, 0)'))
    strokes = forms.JSONField(required=False, widget=forms.HiddenInput, validators=[validate_strokes])
    stroke_aspect_ratio = forms.FloatField(required=False, min_value=.5, max_value=10, widget=forms.HiddenInput)

    class Meta:
        model = Profile
        fields = ['signature']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The saved signature is shown separately; the capture pad starts empty.
        if not self.is_bound:
            self.initial.update(signature='', strokes=None, stroke_aspect_ratio=3)

    def clean(self):
        data = super().clean()
        if data.get('strokes'):
            data['signature'] = None
        elif data.get('signature'):
            from signature_pad import SignaturePadField
            try:
                SignaturePadField().clean(data['signature'], self.instance)
            except forms.ValidationError as error:
                self.add_error('signature', error)
            data['strokes'] = None
        elif not self.errors:
            self.add_error('signature', 'Draw your signature before saving.')
        data['stroke_aspect_ratio'] = data.get('stroke_aspect_ratio') or 3
        return data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.cleaned_data.get('strokes'):
            instance.set_signature_strokes(self.cleaned_data['strokes'], self.cleaned_data['stroke_aspect_ratio'])
        elif self.cleaned_data.get('signature'):
            instance.set_signature_image(self.cleaned_data['signature'])
        if commit:
            if instance.pk:
                instance.save(update_fields=['encrypted_signature'])
            else:
                instance.save()
        return instance
