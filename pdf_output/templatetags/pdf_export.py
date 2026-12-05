from django import template
from pdf_output.forms import PDFExportForm

register = template.Library()


@register.simple_tag
def pdf_export_form():
    return PDFExportForm()
