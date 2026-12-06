from django import forms

from .models import ContactSubmission


class ContactForm(forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = ContactSubmission
        fields = ['name', 'email', 'subject', 'message']
        widgets = {'message': forms.Textarea(attrs={'rows': 6})}

    def clean_website(self):
        if self.cleaned_data.get('website'):
            raise forms.ValidationError('Spam submission detected.')
        return ''
