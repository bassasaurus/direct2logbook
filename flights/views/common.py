"""Flights HTTP views: common."""
from flights.forms import ApproachFormSet, HoldingFormSet
from django.db import transaction
from django.views.generic import DeleteView
from profile.views import ProfileNotActiveMixin
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, reverse
from accounts.views import LoginRequiredMixin


class OwnObjectMixin(ProfileNotActiveMixin):

    def test_func(self):
        obj = self.get_object()
        return obj.user_id == self.request.user.pk and super().test_func()

    def handle_no_permission(self):

        return redirect(reverse('home'))


class UserOwnedFormViewMixin:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        self._submitted_form = form
        self._original_pk = form.instance.pk
        return form

    def dispatch(self, request, *args, **kwargs):
        if request.method not in ('POST', 'PUT', 'PATCH'):
            return super().dispatch(request, *args, **kwargs)
        from django.db import DatabaseError
        from logbook.db_errors import database_feedback, logger
        try:
            with transaction.atomic():
                return super().dispatch(request, *args, **kwargs)
        except DatabaseError as error:
            logger.exception('Database failure saving logbook form')
            form = getattr(self, '_submitted_form', None)
            if form is None:
                raise
            feedback, status = database_feedback(error, {'imported': 'imported totals'}.get(self.model._meta.model_name, self.model._meta.model_name))
            form.instance.pk = self._original_pk
            self.object = form.instance if self._original_pk else None
            for field, messages in feedback.items():
                for message in messages:
                    form.add_error(field if field in form.fields else None, message)
            context = {'form': form}
            from .records import FlightCreate
            if isinstance(self, FlightCreate):
                context.update(approaches=ApproachFormSet(request.POST), holding=HoldingFormSet(request.POST))
            return self.render_to_response(self.get_context_data(**context), status=status)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs


class RelatedRecordModalMixin:
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        if request.GET.get('record_modal') == '1':
            response['X-Frame-Options'] = 'SAMEORIGIN'
        return response


class ProtectedReferenceDeleteView(LoginRequiredMixin, OwnObjectMixin, ProfileNotActiveMixin, DeleteView):
    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        can_delete = self.object.can_delete()
        return self.render_to_response(
            self.get_context_data(can_delete=can_delete),
            status=200 if can_delete else 409,
        )

    def form_valid(self, form):
        return self.delete(self.request)

    @transaction.atomic
    def delete(self, request, *args, **kwargs):
        self.object = self.get_object(self.get_queryset().select_for_update())
        if not self.object.can_delete():
            return self.render_to_response(self.get_context_data(can_delete=False), status=409)
        success_url = self.get_success_url()
        self.object.delete()
        return HttpResponseRedirect(success_url)

