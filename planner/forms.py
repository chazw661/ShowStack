
# planner/forms.py

import json

from django import forms
from django.forms import modelformset_factory
from django.contrib.contenttypes.models import ContentType
from planner.utils import pa_cable_math
from planner.utils import device_patch
from planner.utils.console_patch import _bus_label
from .models import Device, ConsoleInput, ConsoleAuxOutput, ConsoleMatrixOutput
from .models import P1Output
from .models import  ConsoleStereoOutput
from .models import PACableSchedule, PAZone, CommPosition, CommCrewName, CommBeltPack
from .models import Console, MultitrackSession, MultitrackTemplate



class DeviceForm(forms.ModelForm):
    """Full form used when editing an existing Device."""
    class Meta:
        model = Device
        fields = ["name", "input_count", "output_count"]
        

        def clean(self):
            print("=== DEVICEFORM CLEAN METHOD ===")
            cleaned_data = super().clean()
            print(f"Cleaned data: {cleaned_data}")
            print(f"Form errors so far: {self.errors}")
            return cleaned_data
        
        def clean_fieldname(self):
            # Individual field validation
            pass
        
        def save(self, commit=True):
            # Custom save logic
            return super().save(commit)

class NameOnlyForm(forms.ModelForm):
    """
    A stripped‐down ModelForm used only on the very first “Add”:
    only name, input_count and output_count.
    """
    class Meta:
        model = Device
        fields = ["name", "input_count", "output_count"]

# … then your ConsoleInputForm, ConsoleAuxOutputForm, etc. below …


# ─── Console Input Form ────────────────────────────────────────────────────────

class ConsoleInputForm(forms.ModelForm):
    source_hardware = forms.ChoiceField(
        required=False,
        choices=[('', '---------')],
    )
    source_hardware_b = forms.ChoiceField(
        required=False,
        choices=[('', '---------')],
    )

    class Meta:
        model = ConsoleInput
        # Column header for `default_record`. The model keeps its
        # verbose_name ("Include in multitrack") and help_text, so the
        # tooltip is unchanged and no migration is needed.
        labels = {"default_record": "Multitrack"}
        fields = [
            'dante_number',
            'input_ch',
            'source',
            'source_b',
            'source_hardware',
            'source_hardware_b',
            'group',
            'dca',
            'mute',
            'direct_out',
            'omni_in',
            'default_record',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Use inline styles - these WILL work
        self.fields['dante_number'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['input_ch'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['source'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['source_b'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })

        self.fields['source_hardware'].widget.attrs.update({
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['source_hardware_b'].widget.attrs.update({
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['group'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['dca'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['mute'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['direct_out'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })
        self.fields['omni_in'].widget.attrs.update({
            'style': 'text-align: center;',
            'class': 'bg-white text-black rounded-sm',
        })


InputFormSet = modelformset_factory(
    ConsoleInput,
    form=ConsoleInputForm,
    extra=10,
    can_delete=True
)

# ─── Console Output Form ───────────────────────────────────────────────────────

class ConsoleAuxOutputForm(forms.ModelForm):
    class Meta:
        model = ConsoleAuxOutput
        # Column header for `default_record`. The model keeps its
        # verbose_name ("Include in multitrack") and help_text, so the
        # tooltip is unchanged and no migration is needed.
        labels = {"default_record": "Multitrack"}
        fields = [
            'dante_number',
            'aux_number',
            'name',
            'mono_stereo',
            'bus_type',
            'omni_out',
            'default_record',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['dante_number'].widget.attrs.update({
            'class': 'block w-6 text-center align-middle bg-white text-black rounded-sm',
        })

        self.fields['aux_number'].widget.attrs.update({
            'class': 'w-16 text-center align-middle bg-white text-black rounded-sm',
        })
        self.fields['name'].widget.attrs.update({
            'class': 'w-36 text-center align-middle bg-white text-black rounded-sm',
        })
        self.fields['mono_stereo'].widget.attrs.update({
             'class': 'mono-stereo-select'
        })
        self.fields['bus_type'].widget.attrs.update({
            'class': 'w-28 text-center align-middle bg-white text-black rounded-sm',
        })

        self.fields['omni_out'].widget.attrs.update({
            'class': 'w-28 text-center align-middle bg-white text-black rounded-sm',
        })


OutputFormSet = modelformset_factory(
    ConsoleAuxOutput,
    form=ConsoleAuxOutputForm,
    extra=10,
    can_delete=True
)

# ─── Console Matrix Output Form ────────────────────────────────────────────────

class ConsoleMatrixOutputForm(forms.ModelForm):
    class Meta:
        model = ConsoleMatrixOutput
        # Column header for `default_record`. The model keeps its
        # verbose_name ("Include in multitrack") and help_text, so the
        # tooltip is unchanged and no migration is needed.
        labels = {"default_record": "Multitrack"}
        fields = [
            'dante_number',
            'matrix_number',
            'name',
            'mono_stereo',
            'omni_out',
            'default_record',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['dante_number'].widget.attrs.update({
            'class': 'block w-6 text-center align-middle bg-white text-black rounded-sm',
        })

        self.fields['matrix_number'].widget.attrs.update({
            'class': 'w-16 text-center align-middle bg-white text-black rounded-sm',
        })
        self.fields['name'].widget.attrs.update({
            'class': 'w-36 text-center align-middle bg-white text-black rounded-sm',
        })
        self.fields['mono_stereo'].widget.attrs.update({
            'class': 'mono-stereo-select'
        })

        self.fields['omni_out'].widget.attrs.update({
            'class': 'w-28 text-center align-middle bg-white text-black rounded-sm',
        })


MatrixOutputFormSet = modelformset_factory(
    ConsoleMatrixOutput,
    form=ConsoleMatrixOutputForm,
    extra=10,
    can_delete=True
)



# ─── Stereo/Mono Output form ────────────────────────────────────────────────

class ConsoleStereoOutputForm(forms.ModelForm):
    class Meta:
        model = ConsoleStereoOutput
        # Column header for `default_record`. The model keeps its
        # verbose_name ("Include in multitrack") and help_text, so the
        # tooltip is unchanged and no migration is needed.
        labels = {"default_record": "Multitrack"}
        fields = ['dante_number', 'stereo_type', 'name', 'omni_out', 'default_record']
        widgets = {
            'dante_number': forms.NumberInput(attrs={
                'style': 'text-align: center;',
            }),
        }


#----------Device dropdowns--------
from django import forms
from .models import (
    DeviceInput,
    DeviceOutput,
    ConsoleInput,
    ConsoleAuxOutput,
    ConsoleMatrixOutput,
    Console,
)


# planner/forms.py

from django import forms
from django.forms import modelformset_factory
from .models import Device, ConsoleInput, ConsoleAuxOutput, ConsoleMatrixOutput



def port_layout_field():
    """Issue #240: "Fill port types from" a known device's layout. Not a
    model field -- a device has no model. ``DeviceAdmin.save_related`` hands
    the choice to ``port_layouts.apply``, which types only the ports whose
    type is not set."""
    from planner.connections import port_layouts
    return forms.ChoiceField(
        required=False, label='Fill port types from',
        choices=[('', 'No layout')] + port_layouts.CHOICES,
        help_text='Sets Analog / AES on the ports whose type is not set, when you save. '
                  'A port that already has a type is never changed.')


class DeviceForm(forms.ModelForm):
    """Full form used when editing an existing Device."""
    port_layout = port_layout_field()

    class Meta:
        model = Device
        fields = ["name", "input_count", "output_count"]

        def clean(self):
            # Overall form validation
            cleaned_data = super().clean()
            # Your validation logic
            return cleaned_data
        
        def clean_fieldname(self):
            # Individual field validation
            pass
        
        def save(self, commit=True):
            # Custom save logic
            return super().save(commit)

class NameOnlyForm(forms.ModelForm):
    """
    A stripped‐down ModelForm used only on the very first "Add":
    only name, input_count and output_count.
    """
    port_layout = port_layout_field()

    class Meta:
        model = Device
        fields = ["name", "input_count", "output_count"]

# … then your ConsoleInputForm, ConsoleAuxOutputForm, etc. below …




#----------Device dropdowns--------
from django import forms
from django.db.models import Prefetch, IntegerField, Case, When, Value
from django.db.models.functions import Cast
from .models import (
    DeviceInput,
    DeviceOutput,
    ConsoleInput,
    ConsoleAuxOutput,
    ConsoleMatrixOutput,
    ConsoleStereoOutput,
    Console,
)


def _numeric_channel_order(field_name):
    """Safe integer ordering for a CharField channel-number field.

    input_ch / aux_number / matrix_number are CharFields, so we cast to int
    for natural 1, 2, …, 10 order (otherwise "10" sorts before "2"). But a
    bare ``Cast(field, IntegerField())`` raises DataError on PostgreSQL the
    moment ANY row holds a non-numeric value (e.g. a typo'd ``input_ch``),
    which silently broke the whole device I/O dropdown for that project
    (Issue #56). Guard the cast with a regex so non-numeric rows sort to the
    end instead of blowing up the query. Mirrors ConsoleInputInline.get_queryset.
    """
    return Case(
        When(**{f"{field_name}__regex": r'^\d+$'},
             then=Cast(field_name, IntegerField())),
        default=Value(99999),
        output_field=IntegerField(),
    )


SUGGESTION_DOT = '·'  # middle dot between the parts of a suggestion label


def _suggestion(console_name, kind, channel, name, ref=''):
    """One combobox suggestion: what to insert, how to group it, what to show.

    ``value`` is what is written into DeviceInput/DeviceOutput.signal_name —
    the bare source/output name. ``ref`` is the console channel it came from
    ("in:12", "aux:3", "mtx:4", "st:7"): picking the
    suggestion puts it in the port's hidden ``link_ref`` field, so the port is
    saved linked to that channel as well as named after it. Typing the same
    name by hand carries no ref and saves a name only. See
    planner/utils/device_patch.py for the rules.

    The other three are display and filtering. ``console`` is the group the
    panel files this row under — one sticky header per console — and ``bus`` is
    the dimmed channel prefix the row itself shows ("Ch 9", "Aux 6", "St L"),
    so a row reads "Ch 9 · Wless 9" beneath the "FOH PM7" header. ``label`` is
    the whole line, console included: it is both the de-duplication key and
    what the panel filters on, so a console name, a channel number and a
    signal name all narrow the list. Parts we don't have are dropped rather
    than rendered empty — a channel-less row is just its name.
    """
    sep = ' %s ' % SUGGESTION_DOT
    console = (console_name or '').strip()
    channel = (channel or '').strip()
    bus = '%s %s' % (kind, channel) if channel else ''
    return {
        'value': name,
        'console': console,
        'bus': bus,
        'label': sep.join([p for p in (console, bus, name) if p]),
        'ref': ref,
    }


def _device_input_suggestions(project_id):
    """Console input suggestions for the device-input combobox.

    Mirrors the Processor Issue #16 pattern: the inline used to render a
    Console Input dropdown FK. We replaced that with a single free-text
    signal_name combobox + datalist, scoped to the current project so
    names don't leak across shows. From #95 until the link fix a pick saved
    the name only; each suggestion now carries its channel's ``ref`` so a pick
    sets ``console_input`` too (the device PDF's 'Console Source' column and
    the console page read it).

    Each suggestion carries where the name came from — "FOH PM7 · Ch 3 ·
    Kick" — because a bare source name is ambiguous the moment a show runs
    two consoles: "Kick" at FOH and "Kick" on monitors are different
    channels and both belong in the list. De-duplication is therefore on
    the full label, not on the name alone.

    The flat, console-then-channel ordered list this returns is what the panel
    groups under one header per console, so the order here is the order of the
    groups and of the rows inside them.
    """
    if not project_id:
        return []
    seen = set()
    suggestions = []
    # input_ch is a CharField, so cast to int for natural 1, 2, …, 10 order
    # (otherwise "10" sorts before "2"). Issue #28. A non-numeric input_ch
    # must NOT crash the whole query — see _numeric_channel_order (Issue #56).
    qs = (ConsoleInput.objects
          .filter(console__project_id=project_id)
          .exclude(source__isnull=True)
          .exclude(source='')
          .annotate(_ch_num=_numeric_channel_order('input_ch'))
          .order_by('console__name', '_ch_num'))
    rows = qs.values_list('console__name', 'input_ch', 'source', 'pk')
    for console_name, input_ch, source, pk in rows:
        name = (source or '').strip()
        if not name:
            continue
        item = _suggestion(console_name, 'Ch', input_ch, name,
                           device_patch.input_ref(pk))
        if item['label'] in seen:
            continue
        seen.add(item['label'])
        suggestions.append(item)
    return suggestions


def _device_output_suggestions(project_id):
    """Console output names for the device-output datalist.

    Output counterpart of ``_device_input_suggestions``. The output inline
    used to render a Console Output FK dropdown (aux/matrix/stereo). When the
    project had no named console outputs that dropdown was empty, so the whole
    output section looked read-only — the engineer literally had nothing to
    pick and no way to type a name (Issue #65). We replaced it with the same
    free-text signal_name combobox + datalist the input side already uses,
    scoped to the current project. Suggestions are drawn from the project's
    ConsoleAuxOutput / ConsoleMatrixOutput / ConsoleStereoOutput names, ordered
    to match the Console admin inlines (aux first, then matrix, then stereo),
    and labelled with their origin the same way inputs are — "FOH PM7 · Aux 6
    · Drum Fill", with Mtx and St for the matrix and stereo buses.

    Each console is one group in the panel, so a console's aux, matrix and
    stereo rows all land under its single header even though they come from
    three separate queries run one after the other.
    """
    if not project_id:
        return []
    seen = set()
    suggestions = []

    aux_qs = (ConsoleAuxOutput.objects
              .filter(console__project_id=project_id)
              .exclude(name__isnull=True).exclude(name='')
              .annotate(_ch_num=_numeric_channel_order('aux_number'))
              .order_by('console__name', '_ch_num'))
    matrix_qs = (ConsoleMatrixOutput.objects
                 .filter(console__project_id=project_id)
                 .exclude(name__isnull=True).exclude(name='')
                 .annotate(_ch_num=_numeric_channel_order('matrix_number'))
                 .order_by('console__name', '_ch_num'))
    stereo_qs = (ConsoleStereoOutput.objects
                 .filter(console__project_id=project_id)
                 .exclude(name__isnull=True).exclude(name='')
                 .order_by('console__name', 'stereo_type'))

    # (queryset, bus abbreviation, field holding the bus number). Stereo has
    # no number — stereo_type is L/R/M — so its labels read "St L".
    groups = (
        (aux_qs, 'Aux', 'aux_number'),
        (matrix_qs, 'Mtx', 'matrix_number'),
        (stereo_qs, 'St', 'stereo_type'),
    )
    for qs, kind, number_field in groups:
        rows = qs.values_list('console__name', number_field, 'name', 'pk')
        for console_name, number, output_name, pk in rows:
            name = (output_name or '').strip()
            if not name:
                continue
            item = _suggestion(console_name, kind, number, name,
                               device_patch.output_ref(qs.model, pk))
            if item['label'] in seen:
                continue
            seen.add(item['label'])
            suggestions.append(item)
    return suggestions


def _show_link(form, channel_name, label):
    """How a linked port's name box reads on the I/O device page.

    * Blank port name, named channel: the pre-#95 dropdown set the link and
      left the name blank. Show the channel's name -- shown blank, a save
      would read as "cleared".
    * Blank port name, unnamed channel (patched from the Console page before
      the channel was named): a placeholder says what it is linked to.
    * A name that is not the channel's saved name (device_patch.name_not_saved:
      typed on the Console page, page never saved): shown as stored, with a
      "name not saved" note under it.
    """
    port_name = (form.instance.signal_name or '').strip()
    channel_name = (channel_name or '').strip()
    if not port_name and channel_name:
        form.initial['signal_name'] = channel_name
    elif not port_name:
        form.fields['signal_name'].widget.attrs['placeholder'] = f'linked to {label} (unnamed)'
    elif device_patch.name_not_saved(port_name, channel_name):
        form.link_note = (f'name not saved — {label} is saved as “{channel_name}”'
                          if channel_name else f'name not saved — {label} is unnamed')


def device_input_b_choices(project_id):
    """The B picker's options on the I/O device page: every channel on the
    project's (non-template) consoles, one group per console, each reading
    "FOH Ch 3 · Kick" -- the console (a closed select shows no group) and
    the A name, for reference. Unnamed channels are listed
    too: a B can be patched before the channel is named. Built once per
    formset (``DeviceInputInline``), not once per port."""
    choices = [('', '—')]
    if not project_id:
        return choices
    rows = (ConsoleInput.objects
            .filter(console__project_id=project_id, console__is_template=False)
            .annotate(_ch_num=_numeric_channel_order('input_ch'))
            .order_by('console__name', 'console_id', '_ch_num', 'input_ch', 'pk')
            .values_list('console_id', 'console__name', 'pk', 'input_ch', 'source'))
    groups = {}
    for console_id, console_name, pk, input_ch, source in rows:
        label = (f'{console_name} Ch {input_ch}'
                 + (f' · {source.strip()}' if (source or '').strip() else ''))
        groups.setdefault((console_id, console_name), []).append((str(pk), label))
    choices += [(name, options) for (_, name), options in groups.items()]
    return choices


def _b_label(channel):
    name = (channel.source or '').strip()
    return f'{channel.console.name} Ch {channel.input_ch}' + (f' ({name})' if name else '')


class DeviceInputInlineFormSet(forms.BaseInlineFormSet):
    """One B source per channel, across the whole project: two ports of this
    device, or a port here and one on another device, may not both be a
    channel's B. Checked here, not by the DB, so moving a B from In 3 to
    In 1 in one save is fine (see DeviceInput.console_input_b)."""

    def clean(self):
        super().clean()
        claimed = {}     # channel pk -> first form claiming it
        mine = [f.instance.pk for f in self.forms if f.instance.pk]
        for form in self.forms:
            if not hasattr(form, 'cleaned_data') or self._should_delete_form(form):
                continue
            channel = form.cleaned_data.get('b_ref')
            if channel is None:
                continue
            if channel.pk in claimed:
                form.add_error('b_ref', f'{_b_label(channel)} already has a B source on this '
                                        f'device (In {claimed[channel.pk]}). A channel has one '
                                        'B source.')
                continue
            claimed[channel.pk] = form.cleaned_data.get('input_number') or '?'
            other = device_patch.b_taken(channel, exclude=mine)
            if other is not None:
                form.add_error('b_ref', f'{_b_label(channel)} is already B on '
                                        f'{other.device.name} In {other.input_number}. '
                                        'A channel has one B source.')


# "AES" is AES3 (AES/EBU), never AES50; the stored value stays 'aes'.
PORT_TYPE_TITLE = 'Port type: Analog, AES3 or AVB. Not set = offered to every input.'


def _port_type_select(form):
    """The port's type select (issue #240). "Not set" posts '' and is saved
    as NULL (the model field's ``empty_value``). A POST that does not carry
    the field at all -- a page opened before this existed, a script -- must
    not read as "Not set" and wipe the type, so the field is dropped then."""
    field = form.fields['port_type']
    field.choices = [('', 'Not set')] + [c for c in field.choices if c[0]]
    field.widget.attrs.update({'class': 'ss-port-type', 'title': PORT_TYPE_TITLE,
                               'aria-label': 'Port type'})
    form.type_notes = []
    if form.is_bound and not field.disabled and form.add_prefix('port_type') not in form.data:
        del form.fields['port_type']


class DeviceInputInlineForm(forms.ModelForm):
    """Inline form for I/O Device Inputs.

    Single combobox bound to ``signal_name`` — the engineer can type freely
    or pick from a datalist sourced from project ConsoleInput.source values
    (see ``_device_input_suggestions``). The HTML datalist is rendered once
    per inline in ``device_input_grid.html``.

    ``link_ref`` is the hidden half of the combobox: picking a suggestion puts
    that channel's ref in it, typing clears it, and ``save`` turns the pair into
    ``console_input`` + ``signal_name`` by the rules in
    planner/utils/device_patch.py. The ref is resolved inside the current
    project only, and an unresolvable one (another show's channel, or one
    deleted while the page was open) saves the name without a link rather than
    raising an error on a field nobody can see.
    """

    link_ref = forms.CharField(required=False, widget=forms.HiddenInput)
    # The B picker: a channel pk, resolved inside the project in clean_b_ref.
    # Choices come from the formset (device_input_b_choices), once per page.
    b_ref = forms.ChoiceField(required=False, label='B', choices=[('', '—')],
                              widget=forms.Select(attrs={'class': 'ss-b-pick'}))

    class Meta:
        model = DeviceInput
        fields = ("input_number", "signal_name", "port_type")
        widgets = {
            'signal_name': forms.TextInput(attrs={
                'class': 'vTextField',
                'list': 'device-input-suggestions',
                'autocomplete': 'off',
            }),
        }

    def __init__(self, *args, **kwargs):
        project_id = kwargs.pop('project_id', None)
        b_choices = kwargs.pop('b_choices', None)
        super().__init__(*args, **kwargs)
        self.project_id = project_id
        self.fields['input_number'].required = False
        self.fields['signal_name'].required = False
        _port_type_select(self)
        self.input_suggestions = _device_input_suggestions(project_id)

        # B: its own stored link, never the name.
        if b_choices is None:
            b_choices = device_input_b_choices(project_id)
        b_channel = self.instance.console_input_b if self.instance.console_input_b_id else None
        if b_channel is not None:
            self.initial['b_ref'] = str(b_channel.pk)
            listed = {v for _, opts in b_choices[1:] for v, _ in opts}
            if str(b_channel.pk) not in listed:   # a template console's, say: keep it shown
                b_choices = b_choices + [(str(b_channel.pk), _b_label(b_channel))]
        self.fields['b_ref'].choices = b_choices
        self.fields['b_ref'].widget.attrs['title'] = 'B input: the channel this port feeds as B'
        self.b_note = ('same port as A' if b_channel is not None
                       and self.instance.console_input_id == b_channel.pk else '')

        # (DeviceInputInline select_related()s console_input and its console.)
        channel = self.instance.console_input if self.instance.console_input_id else None
        self.link_note = ''
        if channel is not None:
            self.initial['link_ref'] = device_patch.input_ref(channel.pk)
            _show_link(self, channel.source, f'{channel.console.name} Ch {channel.input_ch}')
        self.fields['signal_name'].widget.attrs['data-link-field'] = self['link_ref'].auto_id

    def clean_b_ref(self):
        """The project's ConsoleInput the B picker names, or None. A pk from
        another project (or deleted meanwhile) is an error: unlike link_ref
        this field is the one the engineer sees and can correct."""
        value = self.cleaned_data.get('b_ref') or ''
        if not value:
            return None
        channel = (ConsoleInput.objects.select_related('console')
                   .filter(pk=value, console__project_id=self.project_id).first()
                   if value.isdigit() and self.project_id else None)
        if channel is None:
            raise forms.ValidationError('That channel is not in this project any more.')
        return channel

    def save(self, commit=True):
        instance = super().save(commit=False)
        channel = device_patch.resolve_input_ref(
            self.cleaned_data.get('link_ref'), self.project_id)
        device_patch.apply_input_link(
            instance, self.cleaned_data.get('signal_name'), channel,
            initial_name=self.initial.get('signal_name') or '')
        if 'b_ref' in self.cleaned_data and not self.fields['b_ref'].disabled:
            device_patch.link_input_port_b(instance, self.cleaned_data['b_ref'])
        if commit:
            instance.save()
        return instance


class DeviceOutputInlineForm(forms.ModelForm):
    """Inline form for I/O Device Outputs.

    Single combobox bound to ``signal_name`` — the engineer can type freely
    or pick from a datalist sourced from the project's console output names
    (see ``_device_output_suggestions``). The HTML datalist is rendered once
    per inline in ``device_output_grid.html``.

    This replaces the old Console Output FK dropdown, which rendered empty
    (and therefore looked locked/read-only) whenever the project had no named
    console outputs — the engineer had nothing to select and no way to type a
    name (Issue #65). Mirrors ``DeviceInputInlineForm``, including the hidden
    ``link_ref``: picking an Aux, Matrix or Stereo suggestion sets the
    content_type/object_id generic link as well as the name. Downstream consumers
    (P1/Galaxy processor dropdowns, Signal Flow) read ``signal_name`` directly.
    """

    link_ref = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = DeviceOutput
        fields = ("output_number", "signal_name", "port_type")
        widgets = {
            'signal_name': forms.TextInput(attrs={
                'class': 'vTextField',
                'list': 'device-output-suggestions',
                'autocomplete': 'off',
            }),
        }

    def __init__(self, *args, **kwargs):
        project_id = kwargs.pop('project_id', None)
        super().__init__(*args, **kwargs)
        self.project_id = project_id
        self.fields['output_number'].required = False
        self.fields['signal_name'].required = False
        _port_type_select(self)
        self.output_suggestions = _device_output_suggestions(project_id)

        # Same as inputs. DeviceOutputInline prefetches console_output and its
        # console; a link to a bus that no longer exists resolves to None and
        # is shown as unlinked.
        bus = self.instance.console_output if self.instance.object_id else None
        ref = device_patch.output_ref_for(self.instance) if bus is not None else ''
        self.link_note = ''
        if ref:
            self.initial['link_ref'] = ref
            _show_link(self, bus.name, f'{bus.console.name} {_bus_label(bus)}')
        self.fields['signal_name'].widget.attrs['data-link-field'] = self['link_ref'].auto_id

    def save(self, commit=True):
        instance = super().save(commit=False)
        bus = device_patch.resolve_output_ref(
            self.cleaned_data.get('link_ref'), self.project_id)
        device_patch.apply_output_link(
            instance, self.cleaned_data.get('signal_name'), bus,
            initial_name=self.initial.get('signal_name') or '')
        if commit:
            instance.save()
        return instance





    #---------Amps------

   # Updated forms based on spreadsheet analysis
# Add these forms to your existing forms.py file

from django import forms
from .models import Location, Amp, AmpChannel

class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ['name', 'description']  # Removed location_type
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter location name (e.g., HL LA Racks, HR LA Racks)'
            }),
            # Removed location_type widget
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Optional description of this location'
            }),
        }


class AmpForm(forms.ModelForm):
    class Meta:
        model = Amp
        fields = ['location', 'amp_model', 'name', 'ip_address', 
          'nl4_a_pair_1', 'nl4_a_pair_2', 
          'nl4_b_pair_1', 'nl4_b_pair_2',
          'cacom_1_ch1', 'cacom_1_ch2', 'cacom_1_ch3', 'cacom_1_ch4',
          'cacom_2_ch1', 'cacom_2_ch2', 'cacom_2_ch3', 'cacom_2_ch4',
          'cacom_3_ch1', 'cacom_3_ch2', 'cacom_3_ch3', 'cacom_3_ch4',
          'cacom_4_ch1', 'cacom_4_ch2', 'cacom_4_ch3', 'cacom_4_ch4']
        
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Amp name or identifier'
            }),
            'ip_address': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': '192.168.1.100',
                'pattern': r'^(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)$'
            }),
            'manufacturer': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Lab.gruppen, Crown, QSC'
            }),
            'model_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Model number'
            }),
            'channel_count': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '1',
                'max': '16',
                'value': '4'
            }),
            'avb_stream_input': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'AVB stream source'
            }),
            'analogue_input_count': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'max': '32'
            }),
            'aes_input_count': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'max': '16'
            }),
            'cacom_output': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
            'preset_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Active preset name'
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Additional notes about this amp'
            }),
        }
    
    def clean_ip_address(self):
        """Validate IP address format"""
        ip = self.cleaned_data.get('ip_address')
        if ip:
            parts = ip.split('.')
            if len(parts) != 4:
                raise forms.ValidationError("Invalid IP address format")
            try:
                for part in parts:
                    num = int(part)
                    if not 0 <= num <= 255:
                        raise forms.ValidationError("IP address octets must be between 0 and 255")
            except ValueError:
                raise forms.ValidationError("IP address must contain only numbers and dots")
        return ip
    
    def clean(self):
        """Check for duplicate IP addresses in the same location"""
        cleaned_data = super().clean()
        location = cleaned_data.get('location')
        ip_address = cleaned_data.get('ip_address')
        
        if location and ip_address:
            existing_amp = Amp.objects.filter(
                location=location, 
                ip_address=ip_address
            ).exclude(pk=self.instance.pk if self.instance else None)
            
            if existing_amp.exists():
                raise forms.ValidationError(
                    f"An amp with IP address {ip_address} already exists in {location.name}"
                )
        
        return cleaned_data



class AmpChannelInlineForm(forms.ModelForm):
    class Meta:
        model = AmpChannel
        fields = ['channel_number', 'channel_name', 'avb_stream', 'aes_input', 'analog_input']
        
        widgets = {
            'channel_number': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '1',
                'max': '16'
            }),
            'channel_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Left, Right, Center, Sub'
            }),
            'avb_stream': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'AVB stream assignment'
            }),
            'analogue_input': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Analogue input source'
            }),
            'aes_input': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'AES input source'
            }),
            
            
            'is_active': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Channel notes'
            }),
        }
    
    def clean(self):
        """Ensure channel number is unique within the amp"""
        cleaned_data = super().clean()
        amp = cleaned_data.get('amp') or (self.instance.amp if self.instance and self.instance.pk else None)
        channel_number = cleaned_data.get('channel_number')
        
        if amp and channel_number:
            existing_channel = AmpChannel.objects.filter(
                amp=amp,
                channel_number=channel_number
            ).exclude(pk=self.instance.pk if self.instance else None)
            
            if existing_channel.exists():
                raise forms.ValidationError(
                    f"Channel {channel_number} already exists for {amp.name}"
                )
        
        return cleaned_data


# Inline form for use in admin
class AmpChannelInlineForm(forms.ModelForm):
    class Meta:
        model = AmpChannel
        fields = ['channel_number', 'channel_name', 'avb_stream', 'aes_input', 'analog_input']
        widgets = {
            'channel_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Channel Name'
            }),
            'aes_input': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'AES Input'
            }),
            'analog_input': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Analog Input'
            }),
        }





    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        if 'channel_number' in self.fields:
            self.fields['channel_number'].disabled = True
        
        # Remove all the AVB customization - let Django use the model's choices
        # Delete the entire "if 'avb_stream' in self.fields:" section




        # Hide input fields based on amp model capabilities (if we have an instance)
        if self.instance and self.instance.amp_id:
            try:
                amp = self.instance.amp
                if amp.amp_model:
                    # Hide fields based on what the amp model supports
                    if not amp.amp_model.has_avb_inputs:
                        if 'avb_stream' in self.fields:
                            self.fields['avb_stream'].widget = forms.HiddenInput()
                    if not amp.amp_model.has_aes_inputs:
                        if 'aes_input' in self.fields:
                            self.fields['aes_input'].widget = forms.HiddenInput()
                    if not amp.amp_model.has_analog_inputs:
                        if 'analog_input' in self.fields:
                            self.fields['analog_input'].widget = forms.HiddenInput()
            except:
                pass  # If there's any error, just show all fields


#-------P1 Processor-----

# Add these to your forms.py

from django import forms
from .models import P1Processor, P1Input, P1Output, DeviceOutput


def _picker_only_for_aes_and_analog(form):
    """PR 2b-3: AES and Analog inputs pick their source from the processor
    page's datalist (``connections.processor_sources``, built once per page
    by the inline). AVB inputs are network streams: free text, no list."""
    if form.instance.input_type not in ('AES', 'ANALOG'):
        form.fields['label'].widget.attrs.pop('list', None)
    else:
        # Issue #240: one datalist per input type ("...-aes", "...-analog"),
        # each listing the outputs of that type first.
        attrs = form.fields['label'].widget.attrs
        attrs['list'] = f"{attrs['list']}-{form.instance.input_type.lower()}"


class P1InputInlineForm(forms.ModelForm):
    """Form for P1 Input inline admin.

    Issue #16: single combobox for the channel name. The HTML datalist is
    rendered once per inline in the template (see p1_input_inline.html).
    """
    class Meta:
        model = P1Input
        fields = ['input_type', 'channel_number', 'label']
        widgets = {
            'label': forms.TextInput(attrs={
                'class': 'vTextField',
                'list': 'p1-input-suggestions',
                'autocomplete': 'off',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _picker_only_for_aes_and_analog(self)

class P1OutputInlineForm(forms.ModelForm):
    """Form for P1 Output inline admin"""
    class Meta:
        model = P1Output
        fields = ['output_type', 'channel_number', 'label', 'assigned_bus']
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Customize the bus dropdown
        if 'assigned_bus' in self.fields:
            self.fields['assigned_bus'].empty_label = "-- Not assigned --"


class P1ImportForm(forms.Form):
    """Form for importing P1 configuration from L'Acoustics Network Manager"""
    config_file = forms.FileField(
        label="P1 Configuration File",
        help_text="Upload an exported P1 configuration file from L'Acoustics Network Manager (optional)",
        required=False,
        widget=forms.FileInput(attrs={'accept': '.xml,.json,.p1,.txt'})
    )
    
    def clean_config_file(self):
        file = self.cleaned_data.get('config_file')
        
        if file:
            # Validate file type
            if not file.name.endswith(('.xml', '.json', '.p1', '.txt')):
                raise forms.ValidationError("Invalid file format. Please upload a P1 configuration file.")
            
            # Check file size (limit to 10MB)
            if file.size > 10 * 1024 * 1024:
                raise forms.ValidationError("File too large. Maximum size is 10MB.")
        
        return file


class P1ProcessorAdminForm(forms.ModelForm):
    """Custom form for P1 Processor admin"""
    class Meta:
        model = P1Processor
        fields = '__all__'
    
    import_config = forms.FileField(
        required=False,
        help_text="Optionally import configuration from L'Acoustics Network Manager file",
        widget=forms.FileInput(attrs={'accept': '.xml,.json,.p1,.txt'})
    )
    
    def save(self, commit=True):
        instance = super().save(commit=commit)
        
        # Handle config import if provided
        if self.cleaned_data.get('import_config'):
            # TODO: Implement import logic based on file format
            # This would parse the file and update the P1Input/P1Output records
            pass
        
        return instance
    


    #--------Galaxy Processor-----

    # Add these to your forms.py file after the P1 processor forms

from .models import GalaxyProcessor, GalaxyInput, GalaxyOutput

class GalaxyInputInlineForm(forms.ModelForm):
    """Form for GALAXY Input inline admin.

    Issue #16: single combobox for the channel name. The HTML datalist is
    rendered once per inline in the template (see galaxy_input_inline.html).
    """
    class Meta:
        model = GalaxyInput
        fields = ['input_type', 'channel_number', 'label']
        widgets = {
            'label': forms.TextInput(attrs={
                'class': 'vTextField',
                'list': 'galaxy-input-suggestions',
                'autocomplete': 'off',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _picker_only_for_aes_and_analog(self)


class GalaxyOutputInlineForm(forms.ModelForm):
    """Form for GALAXY Output inline admin"""
    class Meta:
        model = GalaxyOutput
        fields = ['output_type', 'channel_number', 'label', 'assigned_bus', 'destination']
        widgets = {
            'label': forms.TextInput(attrs={'class': 'vTextField'}),
            'destination': forms.TextInput(attrs={'class': 'vTextField', 'placeholder': 'e.g., Amp 1 Ch 3'}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Customize the bus dropdown
        if 'assigned_bus' in self.fields:
            self.fields['assigned_bus'].empty_label = "-- Not assigned --"
            self.fields['assigned_bus'].required = False
        
        # Make destination field optional
        if 'destination' in self.fields:
            self.fields['destination'].required = False


class GalaxyProcessorAdminForm(forms.ModelForm):
    """Custom form for GALAXY Processor admin"""
    class Meta:
        model = GalaxyProcessor
        fields = '__all__'
    
    import_config = forms.FileField(
        required=False,
        help_text="Optionally import configuration from Meyer Compass file",
        widget=forms.FileInput(attrs={'accept': '.xml,.json,.compass,.txt'})
    )
    
    def save(self, commit=True):
        instance = super().save(commit=commit)
        
        # Handle config import if provided
        if self.cleaned_data.get('import_config'):
            # TODO: Implement import logic based on Meyer Compass format
            pass
        
        return instance 
    


    #-----------PA Cable--------


from .models import PACableLink, PACableSchedule, PAZone

class PACableForm(forms.ModelForm):
    class Meta:
        model = PACableSchedule
        fields = [
            'label', 'destination', 'count', 'cable', 
            'notes', 'drawing_ref'  # Removed count2 and fan_out
        ]
        
        widgets = {
            'label': forms.Select(attrs={
                'class': 'form-control',
                'style': 'width: 100px;'
            }),
            'destination': forms.TextInput(attrs={
                'class': 'form-control',
                'style': 'width: 120px;',
                'placeholder': 'SL Amp Rack'
            }),
            'count': forms.NumberInput(attrs={
                'class': 'form-control',
                'style': 'width: 60px;',
                'min': '1'
            }),
            'cable': forms.Select(attrs={
                'class': 'form-control',
                'style': 'width: 120px;'
            }),
           
            'notes': forms.TextInput(attrs={
                'class': 'form-control',
                'style': 'width: 150px;',
                'placeholder': 'Clr. 1 Top 2'
            }),
            'drawing_ref': forms.TextInput(attrs={
                'class': 'form-control',
                'style': 'width: 80px;',
                'placeholder': 'Dim ref'
            })
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Set field labels to match spreadsheet
        self.fields['label'].label = 'Label'
        self.fields['destination'].label = 'Destination'
        self.fields['count'].label = 'Count'
        self.fields['cable'].label = 'Cable'
        self.fields['count2'].label = 'Count'
        self.fields['fan_out'].label = 'Fan Out'
        self.fields['notes'].label = 'Notes'
        self.fields['drawing_ref'].label = 'Drawing Ref'


class JumperLengthMixin:
    """Length is ignored for jumper types, and required for everything else.

    A jumper ("NL4 Jumper") is a short box-to-box link ordered by quantity,
    so its length input is hidden by pa_cable_jumpers.js and nothing is
    posted for it. That means the field cannot stay form-required, and it
    also means a *stored* length on an old jumper row must survive untouched
    -- the rule is that jumper lengths are ignored, not cleared.

    Shared by the add/change form and the changelist grid so the two cannot
    disagree about when a length is needed.
    """

    #: Attribute the JS reads to learn which options are jumpers, so the
    #: list of jumper types stays in pa_cable_math and nowhere else.
    JUMPER_DATA_ATTR = 'data-jumper-values'

    def _init_jumper_length(self):
        if 'length' in self.fields:
            # Not removed from the form: the input has to stay in the DOM so
            # switching the type back to a cable reveals it again with no
            # reload. clean() below re-imposes it for non-jumpers.
            self.fields['length'].required = False
        if 'cable' in self.fields:
            self.fields['cable'].widget.attrs[self.JUMPER_DATA_ATTR] = (
                json.dumps(sorted(pa_cable_math.jumper_type_values())))

    def _cable_type(self, cleaned):
        """The row's cable type, whether or not it is editable on this form.

        The changelist grid only edits count and length, so there the type
        comes from the stored instance.
        """
        if 'cable' in self.fields:
            return cleaned.get('cable') or getattr(self.instance, 'cable', None)
        return getattr(self.instance, 'cable', None)

    def _clean_jumper_length(self, cleaned):
        if pa_cable_math.is_jumper(self._cable_type(cleaned)):
            # Keep whatever is stored. `self.instance` still holds the DB
            # value here -- ModelForm._post_clean runs after clean().
            cleaned['length'] = (
                self.instance.length if self.instance.pk else 0)
            # A blank length on a jumper is not an error to report.
            self.errors.pop('length', None)
        elif cleaned.get('length') in (None, ''):
            self.add_error(
                'length',
                'Enter a length, or choose a Jumper type if this is a short '
                'box-to-box link.',
            )
        return cleaned


class PACableLinkForm(forms.ModelForm):
    """One daisy-chain link, in the Links inline on a PA cable run.

    The same length rule as the run's: a jumper type has no length, every
    other type needs one. ``order`` is hidden; pa_cable_links.js writes each
    row's position into it on submit, and the admin renumbers after saving.
    """

    class Meta:
        model = PACableLink
        fields = ('order', 'quantity', 'cable', 'length', 'note')
        widgets = {
            'order': forms.HiddenInput(),
            'quantity': forms.NumberInput(attrs={'min': 1, 'style': 'width: 60px;'}),
            'length': forms.NumberInput(attrs={'min': 1, 'style': 'width: 70px;'}),
            'note': forms.TextInput(attrs={'style': 'width: 220px;'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'cable' in self.fields:
            self.fields['cable'].widget.attrs[JumperLengthMixin.JUMPER_DATA_ATTR] = (
                json.dumps(sorted(pa_cable_math.jumper_type_values())))
        if 'order' in self.fields:
            self.fields['order'].required = False

    def clean(self):
        cleaned = super().clean()
        if 'cable' not in self.fields:
            return cleaned
        if not cleaned.get('order'):
            cleaned['order'] = 0
        if pa_cable_math.is_jumper(cleaned.get('cable')):
            # Ordered by quantity. Nothing is posted for the hidden input,
            # and nothing is stored either.
            cleaned['length'] = None
            self.errors.pop('length', None)
        elif cleaned.get('length') in (None, '') and 'length' not in self.errors:
            self.add_error(
                'length',
                'Enter this link\'s length, or choose a Jumper type.',
            )
        return cleaned


class PACableChangelistForm(JumperLengthMixin, forms.ModelForm):
    """The list_editable grid row. Count and length only; see the mixin."""

    class Meta:
        model = PACableSchedule
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_jumper_length()

    def clean(self):
        return self._clean_jumper_length(super().clean())


class PACableInlineForm(JumperLengthMixin, forms.ModelForm):
    """Inline form for admin interface"""

    from_field = 'amp'      # where "no From" is reported

    class Meta:
        model = PACableSchedule
        fields = '__all__'
        widgets = {
            'color': forms.TextInput(attrs={'type': 'color', 'value': '#FFFFFF'}),
        }


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_jumper_length()

        # Customize field widgets for inline display. A viewer's form has
        # none of these: read-only fields are left off it.
        for name, width in (('destination', 120), ('count', 60), ('notes', 150),
                            ('drawing_ref', 80)):
            if name in self.fields:
                self.fields[name].widget.attrs['style'] = f'width: {width}px;'

        # "To" is required on a new run unless arrays are linked; clean()
        # says so on the right field, so the field itself is optional.
        if 'destination' in self.fields:
            self.fields['destination'].required = False

    def clean(self):
        """One entry mode (PR 2b-1).

        A new run needs a From (an amp or an amp rack) and a To (typed text,
        or at least one linked array). A run saved before this rule keeps
        saving as it is: no row is converted. Picking an amp sets the rack to
        the amp's own, so the two never disagree.
        """
        cleaned = self._clean_jumper_length(super().clean())
        amp = cleaned.get('amp')
        if amp is not None and 'amp_location' in self.fields:
            cleaned['amp_location'] = amp.location
        if self.instance.pk or self.from_field not in self.fields:
            return cleaned
        if amp is None and not cleaned.get('amp_location'):
            self.add_error(self.from_field, 'Pick the amp, or the amp rack, this cable leaves from.')
        arrays = cleaned.get('speaker_arrays')     # a queryset; absent when the project has none
        if not (cleaned.get('destination') or '').strip() and not (arrays is not None
                                                                     and arrays.exists()):
            self.add_error('destination', 'Type where this cable goes, or link a speaker array.')
        return cleaned


class PACableRunForm(PACableInlineForm):
    """The PA cable change form: one grouped From picker.

    One <optgroup> per amp rack, in the rack page's order: the rack itself
    ("House Left — whole rack"), then its amps ("Amp 01 · LA12X").
    A rack sets amp_location only; an amp sets amp and its rack. The two model
    fields stay; the admin shows ``source`` in their place and sets
    ``project`` on the form class (see PACableAdmin.get_form).
    """

    from_field = 'source'
    project = None

    source = forms.ChoiceField(
        label='From', required=False,
        help_text='The amp this cable leaves from, or the whole rack.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'source' not in self.fields:
            return
        from planner.models import Amp, AmpLocation
        project = self.project or (self.instance.project if self.instance.project_id else None)
        racks = (AmpLocation.objects.filter(project=project).order_by('sort_order', 'name')
                 if project else AmpLocation.objects.none())
        amps = {}
        for amp in (Amp.objects.filter(project=project).select_related('amp_model')
                    .order_by('sort_order', 'name') if project else ()):
            amps.setdefault(amp.location_id, []).append(amp)
        self._racks = {r.pk: r for r in racks}
        self._amps = {a.pk: a for group in amps.values() for a in group}
        choices = [('', '---------')]
        for rack in racks:
            options = [(f'rack:{rack.pk}', f'{rack.name} — whole rack')]
            options += [(f'amp:{a.pk}', self.amp_label(a)) for a in amps.get(rack.pk, ())]
            choices.append((rack.name, options))
        self.fields['source'].choices = choices
        if self.instance.amp_id:
            self.initial.setdefault('source', f'amp:{self.instance.amp_id}')
        elif self.instance.amp_location_id:
            self.initial.setdefault('source', f'rack:{self.instance.amp_location_id}')

    @staticmethod
    def amp_label(amp):
        model = amp.amp_model.model_name if amp.amp_model_id else ''
        return f'{amp.name} · {model}' if model else amp.name

    def clean(self):
        picked = self.cleaned_data.get('source') or ''
        kind, _, pk = picked.partition(':')
        amp = self._amps.get(int(pk)) if kind == 'amp' else None
        rack = amp.location if amp else (self._racks.get(int(pk)) if kind == 'rack' else None)
        self.cleaned_data.update(amp=amp, amp_location=rack)
        cleaned = super().clean()
        if 'source' in self.fields:
            # amp / amp_location are not form fields here, so construct_instance
            # leaves them alone: set them on the instance directly.
            self.instance.amp = amp
            self.instance.amp_location = rack
        return cleaned


# Formset for bulk entry (like spreadsheet rows)
PACableFormSet = forms.modelformset_factory(
    PACableSchedule,
    form=PACableForm,
    extra=10,  # Show 10 empty rows by default
    can_delete=True,
    can_order=False
)


# Form for managing PA Zones
class PAZoneForm(forms.ModelForm):
    class Meta:
        model = PAZone
        fields = ['name', 'zone_type', 'sort_order']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'style': 'width: 100px;',
                'placeholder': 'HL'
            }),
            'zone_type': forms.Select(attrs={
                'class': 'form-control',
                'style': 'width: 150px;'
            }),
            'sort_order': forms.NumberInput(attrs={
                'class': 'form-control',
                'style': 'width: 80px;',
                'min': '1'
            }),
        }



        #-----Comm Beltpack form
# Form for managing Comm Belt Packs with dynamic dropdowns
class CommBeltPackAdminForm(forms.ModelForm):
    """Custom form to handle dynamic field display based on system type"""
    
    position_select = forms.ModelChoiceField(
        queryset=CommPosition.objects.all(),
        required=False,
        empty_label="-- Select Position --",
        widget=forms.Select(attrs={'class': 'position-select'})
    )
    
    name_select = forms.ModelChoiceField(
        queryset=CommCrewName.objects.all(),
        required=False,
        empty_label="-- Select Name --",
        widget=forms.Select(attrs={'class': 'name-select'})
    )
    
    class Meta:
        model = CommBeltPack
        fields = '__all__'
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Pre-populate dropdowns from saved values
        if self.instance and self.instance.position:
            try:
                pos = CommPosition.objects.get(name=self.instance.position)
                self.fields['position_select'].initial = pos
            except CommPosition.DoesNotExist:
                pass
        
        if self.instance and self.instance.name:
            try:
                crew = CommCrewName.objects.get(name=self.instance.name)
                self.fields['name_select'].initial = crew
            except CommCrewName.DoesNotExist:
                pass
    
    def save(self, commit=True):
        instance = super().save(commit=False)
        
        # DEBUG: Print what we're getting
        print(f"DEBUG position_select: {self.cleaned_data.get('position_select')}")
        print(f"DEBUG name_select: {self.cleaned_data.get('name_select')}")
        print(f"DEBUG instance.position before: {instance.position}")
        print(f"DEBUG instance.name before: {instance.name}")
        
        # Explicitly set position from dropdown
        if self.cleaned_data.get('position_select'):
            instance.position = self.cleaned_data['position_select'].name
        
        # Explicitly set name from dropdown
        if self.cleaned_data.get('name_select'):
            instance.name = self.cleaned_data['name_select'].name
        
        print(f"DEBUG instance.position after: {instance.position}")
        print(f"DEBUG instance.name after: {instance.name}")
        
        if commit:
            instance.save()

        return instance


# ─── Multitrack Session Form (Phase 1 v2.0) ────────────────────────────────────

class MultitrackSessionForm(forms.ModelForm):
    """ModelForm for creating / editing MultitrackSession (MTS-01, MTS-04).

    The `request` kwarg is REQUIRED — used to scope the console queryset
    to the current project. Pass via `MultitrackSessionForm(data, request=request)`.
    """

    class Meta:
        model = MultitrackSession
        fields = [
            'name',
            'console',
            'target_daw',
            'feed_source',
            'track_order_mode',
            'recorder_capacity',
            'notes',
        ]
        widgets = {
            'target_daw': forms.RadioSelect(),
            'feed_source': forms.RadioSelect(),
            'track_order_mode': forms.RadioSelect(),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }

    # Phase 3 — TPL-02 / D-08: owner-scoped template picker.
    # NOT in Meta.fields — MultitrackSession has no `template` FK.
    # The view (multitrack_create_view) consumes this via form.cleaned_data
    # after form.save() returns the new session, then calls
    # template.apply_to_session(session).
    template = forms.ModelChoiceField(
        queryset=MultitrackTemplate.objects.none(),   # set per-request in __init__
        required=False,
        empty_label='— None —',
        label='Start from template (optional)',
        help_text='Picking a template pre-fills the fields below.',
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

        # D-13: scope console queryset to current_project
        if request is not None and getattr(request, 'current_project', None):
            self.fields['console'].queryset = Console.objects.filter(
                project=request.current_project
            )
        else:
            self.fields['console'].queryset = Console.objects.none()

        # D-05: owner-scoped template queryset. Templates intentionally cross
        # all of this user's projects (NOT request.current_project). Setting
        # the queryset in __init__ (per-instance), NOT as a class-level attr,
        # is REQUIRED to close the IDOR vector — a class-level queryset would
        # expose every user's templates in the dropdown (RESEARCH Pitfall 6).
        if request is not None and request.user.is_authenticated:
            self.fields['template'].queryset = MultitrackTemplate.objects.filter(
                created_by=request.user
            ).order_by('name')
        else:
            self.fields['template'].queryset = MultitrackTemplate.objects.none()

        # Required-asterisk styling (UI-SPEC: required fields show *)
        for fname in ('name', 'console', 'target_daw', 'feed_source', 'track_order_mode'):
            if fname in self.fields:
                self.fields[fname].required = True

        self.fields['recorder_capacity'].required = False
        self.fields['notes'].required = False

    def clean_name(self):
        """MTS-02 unique-per-project name validation.

        UI-SPEC error string is binding — copy verbatim.
        """
        name = (self.cleaned_data.get('name') or '').strip()
        if not name:
            raise forms.ValidationError('Name is required.')
        if self.request is None or not getattr(self.request, 'current_project', None):
            raise forms.ValidationError('No active project — cannot validate name.')

        existing = MultitrackSession.objects.filter(
            project=self.request.current_project,
            name=name,
        )
        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.pk)
        if existing.exists():
            raise forms.ValidationError(
                f'A session named "{name}" already exists in this project. '
                f'Pick a different name.'
            )
        return name

    def save(self, commit=True):
        """Auto-fill project from request.current_project on create."""
        instance = super().save(commit=False)
        if not instance.pk and self.request is not None:
            instance.project = self.request.current_project
        if commit:
            instance.save()
        return instance


# ─────────────────────────────────────────────────────────────────────────────
# Phase 2 — Console CSV Import (CSV-01..CSV-05)
# ─────────────────────────────────────────────────────────────────────────────

class ConsoleCsvUploadForm(forms.Form):
    """Upload form for Yamaha Editor channel-label CSVs.

    Creates a NEW Console in the current project from the uploaded CSV — the
    engineer names the console on this form. Accepts a single section CSV or a
    `.zip` of multiple section files.
    """
    console_name = forms.CharField(
        label='New console name',
        required=True,
        max_length=100,
        widget=forms.TextInput(attrs={
            'placeholder': 'e.g. Show A FOH (QL5)',
            'autocomplete': 'off',
        }),
        help_text='A new console with this name will be created in the current project.',
    )
    csv_file = forms.FileField(
        label='CSV or zip',
        required=True,
        widget=forms.FileInput(attrs={'accept': '.csv,.zip'}),
        help_text=(
            'Yamaha CL/QL Editor or Rivage PM Editor export. '
            'Single section CSV, or a .zip of multiple section files.'
        ),
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

    def clean_console_name(self):
        name = (self.cleaned_data.get('console_name') or '').strip()
        if not name:
            raise forms.ValidationError('Console name is required.')
        if self.request is not None and getattr(self.request, 'current_project', None):
            if Console.objects.filter(
                project=self.request.current_project, name__iexact=name
            ).exists():
                raise forms.ValidationError(
                    f'A console named "{name}" already exists in this project. '
                    'Pick a different name.'
                )
        return name

    def clean_csv_file(self):
        f = self.cleaned_data.get('csv_file')
        if f:
            name_lower = (f.name or '').lower()
            if not (name_lower.endswith('.csv') or name_lower.endswith('.zip')):
                raise forms.ValidationError('Upload must be a .csv or .zip file.')
            # 5 MB cap — zip-bomb mitigation. Legitimate Yamaha exports are < 300 KB.
            if f.size > 5 * 1024 * 1024:
                raise forms.ValidationError('File too large. Maximum size is 5 MB.')
        return f


# ─── Comm devices ──────────────────────────────────────────────────────────────

class DatalistTextInput(forms.TextInput):
    """A text box offering ``options`` (a datalist): pick one or type."""

    def __init__(self, options=(), attrs=None):
        super().__init__(attrs)
        self.options = list(options)

    def render(self, name, value, attrs=None, renderer=None):
        from django.utils.html import format_html, format_html_join
        list_id = f"{(attrs or {}).get('id', name)}-options"
        attrs = {**(attrs or {}), 'list': list_id, 'autocomplete': 'off'}
        return format_html('{}<datalist id="{}">{}</datalist>',
                           super().render(name, value, attrs, renderer), list_id,
                           format_html_join('', '<option value="{}"></option>',
                                            ((o,) for o in self.options)))


class CommDeviceForm(forms.ModelForm):
    """A comm device (an intercom main station): its counts, network and IPs.

    On its own page the same POST carries the Comms patch grids; ``clean``
    checks them (``comm_patch.build``) and keeps the checked page as
    ``comm_page`` for the admin to save and the template to redraw. A count
    is not lowered past a patched port."""
    MAX_PORTS = 128
    COUNTS = ('input_count', 'output_count', 'four_wire_count', 'two_wire_count')

    class Meta:
        model = Device
        fields = ['name', 'location', 'input_count', 'output_count', 'four_wire_count',
                  'two_wire_count', 'dante_network', 'primary_ip_address',
                  'secondary_ip_address']
        labels = {'input_count': 'Dante inputs', 'output_count': 'Dante outputs'}

    def clean(self):
        cleaned = super().clean()
        for name in self.COUNTS:
            if (cleaned.get(name) or 0) > self.MAX_PORTS:
                self.add_error(name, f'{self.MAX_PORTS} at most.')
        if not self.instance.pk or not self.instance.is_comm:
            return cleaned
        from planner.connections import comm_patch
        counts = {name: cleaned[name] for name in self.COUNTS if cleaned.get(name) is not None}
        if comm_patch.PRESENT in self.data:
            self.comm_page = comm_patch.build(self.instance, self.data, counts)
            if self.comm_page.errors:
                raise forms.ValidationError('Comms patch not saved: fix the rows marked below.')
        else:
            patched = comm_patch.unbuilt_ports_patched(self.instance, counts)
            if patched:
                raise forms.ValidationError(
                    f"{', '.join(patched)} patched: clear before lowering the count.")
        return cleaned
