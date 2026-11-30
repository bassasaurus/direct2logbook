from django.contrib.auth.models import User, Group
from django.db import transaction
from django.core.validators import validate_slug
from rest_framework import serializers
from rest_framework.fields import SerializerMethodField
from collections import OrderedDict

from flights.models import Flight, Aircraft, TailNumber, Approach, Holding
from flights.record_validation import validate_aircraft, validate_flight, validate_tailnumber

def serializer_owner(serializer):
    request = serializer.context.get('request')
    if request is not None and request.user.is_authenticated:
        return request.user
    if serializer.instance is not None:
        return serializer.instance.user
    raise serializers.ValidationError({'user': 'An authenticated owner is required.'})


def owned_relation(model, owner, value, lookup, field):
    try:
        return model.objects.get(user=owner, **{lookup: value})
    except (model.DoesNotExist, model.MultipleObjectsReturned, TypeError, ValueError):
        raise serializers.ValidationError({
            field: f"This {'tailnumber' if model.__name__ == 'TailNumber' else 'aircraft'} is no longer available. Choose one from your list."
        })


class FriendlyValidationSerializer(serializers.ModelSerializer):
    def get_fields(self):
        fields = super().get_fields()
        for field in fields.values():
            field.error_messages['required'] = 'Required'
            field.error_messages['blank'] = 'Required'
            if isinstance(field, (serializers.FloatField, serializers.DecimalField)):
                from django.core.validators import MinValueValidator
                field.error_messages['min_value'] = 'Hours cannot be negative.'
                for validator in field.validators:
                    if isinstance(validator, MinValueValidator) and validator.limit_value == 0:
                        validator.message = 'Hours cannot be negative.'
                field.validators.insert(0, MinValueValidator(0, 'Hours cannot be negative.'))
        return fields


class UserSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = User
        fields = ['url', 'username', 'email']
        read_only_fields = fields
        extra_kwargs = {'url': {'view_name': 'User-detail'}}


class GroupSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Group
        fields = ['url', 'name']


class AircraftSerializer(FriendlyValidationSerializer):
    revision = SerializerMethodField()
    medium = serializers.BooleanField(required=False, write_only=True)

    @transaction.atomic
    def update(self, instance, validated_data):
        # Classification and its regrouped summaries commit together.
        return super().update(instance, validated_data)

    def get_revision(self, obj):
        from api.revisions import aircraft_revision
        return aircraft_revision(obj)

    # The trusted request owner also feeds per-user uniqueness validation.
    user = serializers.PrimaryKeyRelatedField(
        read_only=True, default=serializers.CurrentUserDefault(),
    )

    class Meta:
        model = Aircraft
        fields = '__all__'
        read_only_fields = ['user', 'is_default', 'image']
        extra_kwargs = {
            'aircraft_category': {'allow_blank': True},
            'aircraft_class': {'allow_blank': True},
        }

    def validate(self, attrs):
        from flights.aircraft_characteristics import normalize_characteristics
        attrs = normalize_characteristics(attrs, self.instance)
        errors = validate_aircraft(attrs, self.instance, user=serializer_owner(self))
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class ApproachSerializer(serializers.ModelSerializer):
    class Meta:
        model = Approach
        fields = '__all__'


class HoldingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Holding
        fields = '__all__'


class FlightApproachWriteSerializer(serializers.ModelSerializer):
    # Existing IDs must remain available for the ownership check below.
    id = serializers.IntegerField(required=False, min_value=1)
    flight_object = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = Approach
        fields = ['id', 'flight_object', 'approach_type', 'number']


class FlightSerializer(FriendlyValidationSerializer):
    distance_nm = serializers.FloatField(read_only=True, allow_null=True)
    validate_airports = serializers.BooleanField(write_only=True, required=False, default=False)
    route_airport_choices = serializers.JSONField(required=False)


    class Meta:
        model = Flight
        fields = ['id', 'user', 'date', 'aircraft_type', 'registration', 'route', 'duration', 'landings_day', 'landings_night',
                    'night', 'instrument', 'cross_country', 'second_in_command', 'pilot_in_command', 'simulated_instrument', 
                    'instructor', 'simulator', 'device_type', 'device_id', 'atd_type', 'instrument_credit_eligible', 'launch_method', 'dual', 'remarks', 'solo', 'hold', 'app_markers', 'app_polylines','approaches', 'holding', 'revision', 'route_airport_choices', 'validate_airports', 'distance_nm',
                    'night_landings_full_stop', 'night_full_stop_count', 'intercepting_tracking', 'training_program', 'operating_rule', 'legacy_operating_rules']
        read_only_fields = ['user', 'legacy_operating_rules']
        extra_kwargs = {'remarks': {'trim_whitespace': False}}

    revision = SerializerMethodField()

    def get_revision(self, obj):
        from api.revisions import flight_revision
        return flight_revision(obj)

    aircraft_type = serializers.StringRelatedField()
    registration = serializers.StringRelatedField()
    approaches = SerializerMethodField(source='get_approaches')
    holding = SerializerMethodField(source='get_holding')

    landings_day = serializers.IntegerField(min_value=0, max_value=20, required=False, allow_null=True)
    landings_night = serializers.IntegerField(min_value=0, max_value=20, required=False, allow_null=True)
    night = serializers.DecimalField(max_digits=6, decimal_places=1, required=False, allow_null=True, coerce_to_string=False)
    instrument = serializers.DecimalField(max_digits=6, decimal_places=1, required=False, allow_null=True, coerce_to_string=False)
    simulated_instrument = serializers.DecimalField(max_digits=6, decimal_places=1, required=False, allow_null=True, coerce_to_string=False)


    def to_internal_value(self, data):
        from flights.route_normalization import normalize_route
        data = data.copy()
        if 'route' in data:
            data['route'] = normalize_route(data['route'])

        if data.get('landings_day') == '':
            data['landings_day'] = None

        if data.get('landings_night') == '':
            data['landings_night'] = None

        if data.get('instrument') == '':
            del data['instrument']

        if data.get('simulated_instrument') == '':
           del data['simulated_instrument']

        if data.get('night') == '':
           del data['night']

        if data.get('holding') == 'false':
            del data['holding']
        
        approach_list = data.get('approaches', [])
        if not isinstance(approach_list, list):
            raise serializers.ValidationError({'approaches': 'Expected a list.'})
        # Preserve the existing mobile form convention for empty approach rows.
        rows = [row for row in approach_list
                if not isinstance(row, dict) or row.get('number') != '']
        nested = FlightApproachWriteSerializer(data=rows, many=True)
        if not nested.is_valid():
            errors = nested.errors
            # Preserve the mobile API's row-indexed list contract across DRF 3.18.
            if isinstance(errors, dict) and all(isinstance(key, int) for key in errors):
                errors = [errors.get(index, {}) for index in range(len(rows))]
            raise serializers.ValidationError({'approaches': errors})

        self._validated_approaches = nested.validated_data
        current_flight_id = self.instance.pk if self.instance is not None else None
        for approach in self._validated_approaches:
            if 'flight_object' in approach:
                if approach['flight_object'] != current_flight_id:
                    raise serializers.ValidationError({
                        'approaches': 'Approaches cannot be moved to another flight.'
                    })
                approach.pop('flight_object')
            if 'id' in approach:
                if current_flight_id is None or not Approach.objects.filter(
                    pk=approach['id'], flight_object_id=current_flight_id,
                ).exists():
                    raise serializers.ValidationError({
                        'approaches': 'Approach does not belong to this flight.'
                    })

        return super(FlightSerializer, self).to_internal_value(data)


    def get_approaches(self, obj):
        approach_queryset = Approach.objects.filter(flight_object=obj.pk)
        return ApproachSerializer(approach_queryset, many=True).data


    def get_holding(self, obj):
        approach_queryset = Holding.objects.filter(flight_object=obj.pk)
        return HoldingSerializer(approach_queryset, many=True).data


    def validate(self, attrs):
        attrs = super().validate(attrs)
        owner = serializer_owner(self)
        sim = attrs.get('simulator', getattr(self.instance, 'simulator', False))
        for field, model, lookup in (
            ('aircraft_type', Aircraft, 'aircraft_type'),
            ('registration', TailNumber, 'registration'),
        ):
            if field == 'registration' and sim and not self.initial_data.get(field):
                attrs[field] = None
            elif field in self.initial_data:
                attrs[field] = owned_relation(
                    model, owner, self.initial_data[field], lookup, field,
                )
            elif self.instance is None:
                raise serializers.ValidationError({field: 'This field is required.'})
        if sim and (attrs.get('device_type', getattr(self.instance, 'device_type', '')) or attrs.get('device_id', getattr(self.instance, 'device_id', ''))):
            attrs['registration'] = None
        from flights.operating_rules import prepare_flight_rule
        prepare_flight_rule(attrs, self.instance, owner)
        errors = validate_flight(attrs, self.instance)
        if errors:
            raise serializers.ValidationError(errors)
        strict = attrs.pop('validate_airports', False)
        if (strict or 'route_airport_choices' in attrs) and attrs.get('route', getattr(self.instance, 'route', '')):
            from api.airport_checks import validate_route_choices
            route = attrs.get('route', self.instance.route if self.instance else '')
            choices = attrs.get('route_airport_choices', self.instance.route_airport_choices if self.instance else {})
            attrs['route_airport_choices'] = validate_route_choices(route, choices, strict)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        flight = Flight.objects.create(**validated_data)
        for approach in self._validated_approaches:
            Approach.objects.create(flight_object=flight, **approach)
        return flight

    @transaction.atomic
    def update(self, instance, validated_data):
        # Recheck ownership under a lock before changing any flight data.
        updates = []
        for approach in self._validated_approaches:
            values = dict(approach)
            approach_id = values.pop('id', None)
            existing = None
            if approach_id is not None:
                existing = Approach.objects.select_for_update().filter(
                    pk=approach_id, flight_object=instance,
                ).first()
                if existing is None:
                    raise serializers.ValidationError({
                        'approaches': 'Approach does not belong to this flight.'
                    })
            updates.append((existing, values))

        instance = super().update(instance, validated_data)
        for existing, values in updates:
            if existing is None:
                Approach.objects.create(flight_object=instance, **values)
            else:
                for name, value in values.items():
                    setattr(existing, name, value)
                existing.save()
        return instance


class TailNumberSerializer(FriendlyValidationSerializer):
    revision = SerializerMethodField()

    def get_revision(self, obj):
        import hashlib
        import json
        values = {field.attname: getattr(obj, field.attname) for field in obj._meta.concrete_fields}
        # False new options must not conflict with edits queued by older clients.
        for field in ('is_125', 'is_137'):
            if not values[field]:
                values.pop(field)
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    # The trusted request owner also feeds per-user uniqueness validation.
    user = serializers.PrimaryKeyRelatedField(
        read_only=True, default=serializers.CurrentUserDefault(),
    )

    aircraft = serializers.StringRelatedField()

    class Meta:
        model = TailNumber
        fields = ['id', 'user', 'registration', 'aircraft', 'is_121', 'is_135', 'is_91', 'is_125', 'is_137', 'revision']
        read_only_fields = ['user', 'is_91', 'is_121', 'is_125', 'is_135', 'is_137']

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if 'aircraft' in self.initial_data:
            value = self.initial_data['aircraft']
            # JSON integers identify database rows; strings identify aircraft
            # types, including numeric designators such as "737".
            lookup = 'pk' if isinstance(value, int) and not isinstance(value, bool) else 'aircraft_type'
            attrs['aircraft'] = owned_relation(
                Aircraft, serializer_owner(self), value, lookup, 'aircraft',
            )
        elif self.instance is None:
            raise serializers.ValidationError({'aircraft': 'This field is required.'})
        errors = validate_tailnumber(attrs, self.instance, user=serializer_owner(self))
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
