"""Port types on I/O device inputs and outputs (issue #240).

A port is Analog, AES, AVB or not set (NULL). An AES or Analog input lists
the outputs of its own type, then those with no type set; an output of
another type is not listed, though its entry still links when typed. A
stored link on a port typed otherwise is kept as it is and warned about,
worked out on every read.

The motivating rig (project 117, generic names here): a stage box with
analog Out 1-5 and AES Out 17-20, the same names on both -- "Foldback" on
Out 5 and Out 20.

Run with::

    python manage.py test planner.tests.test_port_types \\
        --settings=audiopatch.test_settings
"""
import unittest

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from planner.connections import amp_sources, comm_patch, port_layouts, port_types
from planner.connections import processor_sources as PS
from planner.connections import sources as S
from planner.connections.graph import digest, project_graph
from planner.models import (PORT_TYPE_VALUES, PORT_TYPES, CommPort, Connection, Device,
                            DeviceInput, DeviceOutput, P1Input)
from planner.tests.connection_fixtures import ConnectionFixtures
from planner.tests.test_comm_devices import inline_data, make_comm

PLAIN_STATIC = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
NAMES = {1: 'Left', 2: 'Right', 3: 'Sub', 4: 'Mono', 5: 'Foldback',
         17: 'Left', 18: 'Right', 19: 'Sub', 20: 'Foldback'}
HOSTILE = '<img src=x onerror=alert(1)>'


def ct(model):
    return ContentType.objects.get_for_model(model)


def make_box(project, name='Y001', ins=8, outs=24, names=NAMES):
    box = Device.objects.create(project=project, name=name, input_count=ins, output_count=outs)
    DeviceInput.objects.bulk_create(
        DeviceInput(device=box, input_number=n, signal_name='') for n in range(1, ins + 1))
    DeviceOutput.objects.bulk_create(
        DeviceOutput(device=box, output_number=n, signal_name=names.get(n, ''))
        for n in range(1, outs + 1))
    return box


class _Rig(ConnectionFixtures):
    """A P1 ("SL P1"), an amp, and the stage box of issue #240, untyped
    until ``type_ports``."""

    def setUp(self):
        super().setUp()
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        session = self.client.session
        session['current_project_id'] = self.project.pk
        session.save()
        self.sl = self.p1('SL P1')
        self.box = make_box(self.project)

    def out(self, n, box=None):
        return DeviceOutput.objects.get(device=box or self.box, output_number=n)

    def inp(self, n, box=None):
        return DeviceInput.objects.get(device=box or self.box, input_number=n)

    def aes(self, n):
        return P1Input.objects.get(p1_processor__system_processor=self.sl,
                                   input_type='AES', channel_number=n)

    def analog(self, n):
        return P1Input.objects.get(p1_processor__system_processor=self.sl,
                                   input_type='ANALOG', channel_number=n)

    def type_ports(self):
        """Out 1-16 Analog, Out 17-24 AES: the box as it really is."""
        self.box.outputs.filter(output_number__lte=16).update(port_type='analog')
        self.box.outputs.filter(output_number__gte=17).update(port_type='aes')

    def link(self, target, source, transport):
        return Connection.objects.create(
            project=self.project, from_ct=ct(type(source)), from_id=source.pk,
            to_ct=ct(type(target)), to_id=target.pk, transport=transport)

    def set_label(self, target, text):
        target.label = text
        target.save()
        return PS.link_from_text(target)

    def offered(self, slot):
        return [s.text for s in PS.listing(PS.all_sources(self.project), slot)]

    def snapshot(self):
        return sorted(Connection.objects.values_list(
            'pk', 'from_ct_id', 'from_id', 'to_ct_id', 'to_id', 'transport', 'updated_at'))

    def device_url(self, box=None):
        return reverse('admin:planner_device_change', args=[(box or self.box).pk])

    def post_device(self, box=None, **changes):
        """Save the device page as it stands, with ``changes`` on top
        ({'outputs-4-port_type': 'aes', 'port_layout': 'rio3224'}); a value
        of None leaves that field out of the POST altogether."""
        box = box or self.box
        page = self.client.get(self.device_url(box))
        self.assertEqual(page.status_code, 200)
        data = {'name': box.name, 'location': '', 'primary_ip_address': '',
                'secondary_ip_address': '', 'console_connection': box.console_connection,
                'dante_network': box.dante_network, 'port_layout': '', '_continue': '1'}
        data.update(inline_data(page))
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        return self.client.post(self.device_url(box), data, follow=True)

    def messages(self, response):
        return [str(m) for m in response.context['messages']]

    def type_warnings(self):
        return [w for w in project_graph(self.project)['warnings'] if w['kind'] == 'port_type']


# -- the field -----------------------------------------------------------------

class ModelTests(_Rig, TestCase):

    def test_the_field_is_nullable_with_no_default(self):
        for model in (DeviceInput, DeviceOutput):
            with self.subTest(model=model.__name__):
                field = model._meta.get_field('port_type')
                self.assertTrue(field.null)
                self.assertTrue(field.blank)
                self.assertFalse(field.has_default())
                self.assertEqual(field.max_length, 10)
                self.assertEqual(list(field.choices), PORT_TYPES)

    def test_a_new_port_is_untyped_and_stays_untyped(self):
        for port in (self.out(1), self.inp(1)):
            with self.subTest(port=type(port).__name__):
                self.assertIsNone(port.port_type)
                port.signal_name = 'Renamed'
                port.save()
                port.refresh_from_db()
                self.assertIsNone(port.port_type)
        made = DeviceOutput.objects.create(device=self.box, output_number=25)
        made.refresh_from_db()
        self.assertIsNone(made.port_type)

    def test_untyped_is_null_only_an_empty_string_is_refused(self):
        for model, number in ((DeviceInput, 'input_number'), (DeviceOutput, 'output_number')):
            for bad in ('', 'dante', 'analogue'):
                with self.subTest(model=model.__name__, value=bad):
                    with self.assertRaises(IntegrityError), transaction.atomic():
                        model.objects.filter(device=self.box, **{number: 1}).update(port_type=bad)

    def test_the_constraints_are_declared_on_the_models(self):
        for model in (DeviceInput, DeviceOutput):
            names = [c.name for c in model._meta.constraints]
            self.assertEqual(names, [f'{model._meta.model_name}_port_type_valid'])

    def test_every_port_type_is_a_transport(self):
        transports = dict(Connection.TRANSPORT_CHOICES)
        for value, label in PORT_TYPES:
            self.assertEqual(transports.get(value), label, value)
        self.assertEqual(PORT_TYPE_VALUES, ['analog', 'aes', 'avb'])

    def test_an_amps_analog_link_is_stored_as_analog(self):
        """'analog', never 'analogue': a port's type and a link's transport
        are compared as they are stored."""
        self.assertEqual(amp_sources.FIELD_TRANSPORT['analog_input'], 'analog')
        self.assertEqual(PS.INPUT_TRANSPORT['ANALOG'], 'analog')
        ch = self.amp_channel(self.amp('Amp 1'), 1, analog_input='Left · Y001 Out 1')
        conn = amp_sources.link_from_text(ch, 'analog_input')
        self.assertEqual(conn.transport, 'analog')
        self.assertEqual(Connection.COMM_LINKS[('deviceoutput', 'io', 'commport', 'comm')], 'analog')

    def test_project_duplication_keeps_the_types(self):
        self.type_ports()
        self.box.inputs.filter(input_number__lte=4).update(port_type='analog')
        copy = self.project.duplicate(new_name='Copy', duplicate_for_user=self.user)
        box = Device.objects.get(project=copy, name='Y001')
        self.assertEqual(
            list(box.outputs.order_by('output_number').values_list('port_type', flat=True)),
            ['analog'] * 16 + ['aes'] * 8)
        self.assertEqual(
            list(box.inputs.order_by('input_number').values_list('port_type', flat=True)),
            ['analog'] * 4 + [None] * 4)


# -- the pickers ---------------------------------------------------------------

class PickerTests(_Rig, TestCase):

    def test_untyped_ports_are_offered_to_every_input_as_before(self):
        every = [s.text for s in PS.listing(PS.all_sources(self.project))]
        self.assertEqual(len(every), 24)
        self.assertEqual(self.offered('aes'), every)
        self.assertEqual(self.offered('analog'), every)

    def test_matching_first_then_untyped_and_mismatched_not_listed(self):
        self.box.outputs.filter(output_number__in=(1, 2)).update(port_type='analog')
        self.box.outputs.filter(output_number__in=(17, 18)).update(port_type='aes')
        self.box.outputs.filter(output_number=24).update(port_type='avb')
        aes, analog = self.offered('aes'), self.offered('analog')
        self.assertEqual(aes[:2], ['Left · Y001 Out 17', 'Right · Y001 Out 18'])
        self.assertEqual(analog[:2], ['Left · Y001 Out 1', 'Right · Y001 Out 2'])
        self.assertEqual(aes[2], 'Sub · Y001 Out 3')            # then the untyped, in port order
        self.assertEqual(analog[2], 'Sub · Y001 Out 3')
        for hidden in ('Left · Y001 Out 1', 'Right · Y001 Out 2', 'Y001 Out 24'):
            self.assertNotIn(hidden, aes)
        for hidden in ('Left · Y001 Out 17', 'Right · Y001 Out 18', 'Y001 Out 24'):
            self.assertNotIn(hidden, analog)
        self.assertEqual(len(aes), 24 - 3)
        self.assertEqual(len(analog), 24 - 3)

    def test_a_console_output_has_no_type_and_is_offered_to_both(self):
        desk = self.console('FOH PM5')
        self.matrix(desk, 3, name='Lobby')
        self.type_ports()
        for slot in ('aes', 'analog'):
            self.assertIn('Lobby · FOH PM5 Mtx 3', self.offered(slot))

    def test_every_entry_still_links_whatever_the_list_shows(self):
        self.type_ports()
        entries = PS.picker(self.project)
        self.assertEqual(len(entries), 24)
        self.assertIn('Foldback · Y001 Out 5', entries)
        amp_entries = amp_sources.picker(self.project)
        self.assertIn('Foldback · Y001 Out 5', amp_entries['aes_input'])
        self.assertIn('Foldback · Y001 Out 20', amp_entries['analog_input'])

    def test_the_amp_lists_rank_and_filter_the_same_way(self):
        self.p1_out(self.sl, 'AES', 1, 'L Main')
        self.type_ports()
        lists = amp_sources.listing(amp_sources.all_sources(self.project))
        aes, analog = lists['aes_input'], lists['analog_input']
        self.assertIn('L Main · SL P1 AES 1', aes)               # a processor's own AES outputs
        self.assertEqual([t for t in aes if 'Y001' in t],
                         [amp_sources.io_entry('Y001', n, NAMES.get(n, '')) for n in range(17, 25)])
        self.assertEqual([t for t in analog if 'Y001' in t],
                         [amp_sources.io_entry('Y001', n, NAMES.get(n, '')) for n in range(1, 17)])
        self.assertEqual(lists['avb_stream'], [s for s in lists['avb_stream'] if 'Y001' not in s])

    def test_the_tiers(self):
        self.assertEqual(S.tier('aes', 'aes'), S.MATCHING)
        self.assertEqual(S.tier('', 'aes'), S.UNTYPED)
        self.assertEqual(S.tier(None, 'aes'), S.UNTYPED)
        self.assertEqual(S.tier('analog', 'aes'), S.MISMATCHED)
        self.assertEqual(S.tier('analog', ''), S.UNTYPED)

    def test_the_processor_page_has_a_list_per_input_type(self):
        self.type_ports()
        html = self.client.get(reverse('admin:planner_p1processor_change',
                                       args=[self.sl.p1_config.pk])).content.decode()
        self.assertEqual(html.count('<datalist id="p1-input-suggestions-aes">'), 1)
        self.assertEqual(html.count('<datalist id="p1-input-suggestions-analog">'), 1)
        self.assertEqual(html.count('list="p1-input-suggestions-aes"'), 4)
        self.assertEqual(html.count('list="p1-input-suggestions-analog"'), 4)
        aes = html.split('<datalist id="p1-input-suggestions-aes">')[1].split('</datalist>')[0]
        self.assertIn('<option value="Foldback · Y001 Out 20" data-console="Y001" '
                      'data-type="AES">', aes)
        self.assertNotIn('Y001 Out 5"', aes)


class Issue240Tests(_Rig, TestCase):
    """Both wrong links of the issue: neither is offered any more."""

    def setUp(self):
        super().setUp()
        self.type_ports()

    def test_p1_aes_1_to_4_are_offered_out_17_to_20_not_out_1_to_4(self):
        aes = self.offered('aes')
        self.assertEqual(aes[:4], ['Left · Y001 Out 17', 'Right · Y001 Out 18',
                                   'Sub · Y001 Out 19', 'Foldback · Y001 Out 20'])
        for n in (1, 2, 3, 4):
            self.assertNotIn(amp_sources.io_entry('Y001', n, NAMES[n]), aes)

    def test_the_only_foldback_an_aes_input_is_offered_is_out_20(self):
        self.assertEqual([t for t in self.offered('aes') if t.startswith('Foldback')],
                         ['Foldback · Y001 Out 20'])
        self.assertEqual([t for t in self.offered('analog') if t.startswith('Foldback')],
                         ['Foldback · Y001 Out 5'])

    def test_before_typing_the_analog_one_was_first(self):
        """What went wrong: with no types, Out 5 is listed ahead of Out 20."""
        self.box.outputs.update(port_type=None)
        foldbacks = [t for t in self.offered('aes') if t.startswith('Foldback')]
        self.assertEqual(foldbacks, ['Foldback · Y001 Out 5', 'Foldback · Y001 Out 20'])

    def test_the_same_holds_on_the_amp_rack_view(self):
        lists = amp_sources.listing(amp_sources.all_sources(self.project))
        self.assertEqual([t for t in lists['aes_input'] if t.startswith('Foldback')],
                         ['Foldback · Y001 Out 20'])
        import json
        html = self.client.get(reverse('admin:planner_amp_changelist')).content.decode()
        blob = html.split('id="amp-input-sources">')[1].split('</script>')[0]
        page = json.loads(blob)
        self.assertEqual(page, lists)
        self.assertNotIn('Foldback · Y001 Out 5', page['aes_input'])
        self.assertIn('Foldback · Y001 Out 5', page['analog_input'])


# -- typed by hand: the override -----------------------------------------------

class OverrideTests(_Rig, TestCase):
    """A mismatched entry is not listed, but typing it is the engineer's
    call: it links, and every page says so."""

    def setUp(self):
        super().setUp()
        self.type_ports()

    def test_a_processor_input_typed_by_hand_links_and_warns(self):
        conn = self.set_label(self.aes(4), 'Foldback · Y001 Out 5')
        self.assertIsNotNone(conn)
        self.assertEqual((conn.from_id, conn.transport), (self.out(5).pk, 'aes'))
        warnings = self.type_warnings()
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]['detail'],
                         'Out 5 (Foldback) is an Analog port, linked as AES to AES 4')
        html = self.client.get(reverse('admin:planner_p1processor_change',
                                       args=[self.sl.p1_config.pk])).content.decode()
        self.assertEqual(html.count('class="proc-type-note"'), 1)
        self.assertIn('Linked to an Analog output, not AES</span>', html)

    def test_an_amp_input_typed_by_hand_links_and_the_reply_says_so(self):
        ch = self.amp('Amp 1').channels.get(channel_number=1)
        url = reverse('planner:amp_channel_inline_update', args=[ch.pk])
        r = self.client.post(url, {'field': 'aes_input', 'value': 'Foldback · Y001 Out 5'})
        self.assertEqual(r.json(), {'success': True, 'linked': 'Foldback · Y001 Out 5',
                                    'mismatch': 'an Analog output, not AES'})
        self.assertEqual(Connection.objects.get().from_id, self.out(5).pk)
        self.assertEqual(len(self.type_warnings()), 1)
        html = self.client.get(reverse('admin:planner_amp_changelist')).content.decode()
        self.assertIn('amp-link-btn linked mismatch', html)
        self.assertIn('Linked to Foldback · Y001 Out 5: an Analog output, not AES', html)
        # ... and a matching pick says nothing.
        r = self.client.post(url, {'field': 'aes_input', 'value': 'Foldback · Y001 Out 20'})
        self.assertEqual(r.json()['mismatch'], '')
        self.assertEqual(self.type_warnings(), [])


# -- a link made before the port was typed --------------------------------------

class ExistingLinkTests(_Rig, TestCase):

    def setUp(self):
        super().setUp()
        self.conn = self.set_label(self.aes(4), 'Foldback · Y001 Out 5')     # untyped: no warning
        self.assertEqual(self.type_warnings(), [])
        self.before = self.snapshot()

    def retype(self):
        return self.post_device(**{'outputs-4-port_type': 'analog'})

    def test_retyping_the_port_changes_no_link_and_no_text(self):
        r = self.retype()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.out(5).port_type, 'analog')
        self.assertEqual(self.snapshot(), self.before)
        self.assertEqual(self.aes(4).label, 'Foldback · Y001 Out 5')

    def test_the_warning_renders_on_every_page_that_shows_it(self):
        self.retype()
        wiring = self.client.get(reverse('planner:wiring_diagram')).content.decode()
        self.assertIn('Port type does not match the link', wiring)
        self.assertIn('Out 5 (Foldback) is an Analog port, linked as AES to AES 4', wiring)
        device = self.client.get(self.device_url()).content.decode()
        self.assertEqual(device.count('class="ss-type-note"'), 1)
        self.assertIn('Linked as AES, but this is an Analog port', device)
        processor = self.client.get(reverse('admin:planner_p1processor_change',
                                            args=[self.sl.p1_config.pk])).content.decode()
        self.assertIn('Linked to an Analog output, not AES', processor)

    def test_the_warning_is_never_stored_and_goes_when_the_type_does(self):
        self.retype()
        self.assertEqual(len(self.type_warnings()), 1)
        self.post_device(**{'outputs-4-port_type': ''})
        self.assertIsNone(self.out(5).port_type)
        self.assertEqual(self.type_warnings(), [])
        self.assertEqual(self.snapshot(), self.before)

    def test_saving_the_linked_input_again_keeps_the_link(self):
        """Its entry is no longer listed for an AES input, but it is still
        an entry: a save of the same text must not unlink it."""
        self.retype()
        self.assertNotIn('Foldback · Y001 Out 5', self.offered('aes'))
        again = PS.link_from_text(self.aes(4))
        self.assertEqual(again.pk, self.conn.pk)
        self.assertEqual(again.from_id, self.out(5).pk)

    def test_an_amp_inputs_link_survives_a_resave_too(self):
        ch = self.amp('Amp 1').channels.get(channel_number=1)
        url = reverse('planner:amp_channel_inline_update', args=[ch.pk])
        self.client.post(url, {'field': 'aes_input', 'value': 'Left · Y001 Out 1'})
        pk = Connection.objects.get(to_ct=ct(type(ch))).pk
        self.box.outputs.filter(output_number=1).update(port_type='analog')
        r = self.client.post(url, {'field': 'aes_input', 'value': 'Left · Y001 Out 1'})
        self.assertEqual(r.json()['linked'], 'Left · Y001 Out 1')
        self.assertEqual(Connection.objects.get(to_ct=ct(type(ch))).pk, pk)

    def test_the_system_report_lists_it_under_the_device(self):
        from reportlab.platypus import Table

        from planner.utils.pdf_exports.system_report import _section_devices, _styles
        self.retype()

        def cells(story):
            out = []
            for flowable in story:
                for item in getattr(flowable, '_content', [flowable]):
                    if isinstance(item, Table):
                        out += [list(row) for row in item._cellvalues]
            return out

        rows = cells(_section_devices(self.project, _styles(), Device))
        self.assertIn(['Port', 'Signal Name', 'Port type', 'Linked as', 'Linked to'], rows)
        self.assertIn(['Out 5', 'Foldback', 'Analog', 'AES', 'SL P1 AES 4'], rows)
        self.box.outputs.update(port_type=None)
        rows = cells(_section_devices(self.project, _styles(), Device))
        self.assertNotIn(['Port', 'Signal Name', 'Port type', 'Linked as', 'Linked to'], rows)

    def test_the_wiring_pdf_and_dxf_carry_it(self):
        self.retype()
        pdf = self.client.get(reverse('planner:wiring_diagram_pdf'))
        self.assertEqual(pdf.status_code, 200)
        dxf = self.client.get(reverse('planner:wiring_diagram_dxf'))
        self.assertEqual(dxf.status_code, 200)
        import io
        import zipfile
        archive = zipfile.ZipFile(io.BytesIO(dxf.content))
        drawings = [archive.read(name).decode('utf-8', 'replace') for name in archive.namelist()]
        self.assertTrue(any('Port type does not match the link' in text for text in drawings))


# -- the graph -----------------------------------------------------------------

class GraphTests(_Rig, TestCase):

    def test_untyped_ports_never_warn_and_the_digest_is_unchanged(self):
        self.set_label(self.aes(1), 'Left · Y001 Out 1')
        before = digest(project_graph(self.project))
        self.assertEqual(self.type_warnings(), [])
        self.box.outputs.filter(output_number=17).update(port_type='aes')   # not the linked one
        self.assertEqual(self.type_warnings(), [])
        self.assertEqual(digest(project_graph(self.project)), before)

    def test_a_matching_link_does_not_warn(self):
        self.type_ports()
        self.set_label(self.aes(1), 'Left · Y001 Out 17')
        self.set_label(self.analog(1), 'Left · Y001 Out 1')
        self.assertEqual(self.type_warnings(), [])
        self.assertEqual(port_types.mismatches(self.project.pk), [])

    def test_a_link_matched_from_text_is_never_checked(self):
        """Only stored links warn in this PR: a name the matcher resolves
        (rule a) is an inference, and says nothing about the jack."""
        self.type_ports()
        port = self.aes(2)
        port.label = 'Mono'             # names Out 4 (Analog), and is no datalist entry
        port.save()
        self.assertFalse(Connection.objects.exists())
        graph = project_graph(self.project)
        self.assertTrue([e for e in graph['edges'] if e['status'] == 'inferred'])
        self.assertEqual([w for w in graph['warnings'] if w['kind'] == 'port_type'], [])

    def test_a_console_link_is_never_checked(self):
        desk = self.console('FOH PM5')
        bus = self.matrix(desk, 1, name='Left')
        out = self.out(1)
        out.console_output = bus
        out.port_type = 'aes'
        out.save()
        inp = self.inp(1)
        inp.console_input = self.channel(desk, 1, 'Kick')
        inp.port_type = 'aes'
        inp.save()
        self.assertEqual(self.type_warnings(), [])

    def test_the_graph_and_the_pages_find_the_same_links(self):
        self.type_ports()
        self.set_label(self.aes(4), 'Foldback · Y001 Out 5')        # wrong
        self.set_label(self.aes(1), 'Left · Y001 Out 17')           # right
        self.set_label(self.analog(1), 'Right · Y001 Out 18')       # wrong
        ch = self.amp_channel(self.amp('Amp 1'), 1, aes_input='Sub · Y001 Out 3')
        amp_sources.link_from_text(ch, 'aes_input')                 # wrong
        found = port_types.mismatches(self.project.pk)
        self.assertEqual(len(found), 3)
        self.assertEqual(sorted(w['connection'] for w in self.type_warnings()),
                         sorted(m.connection for m in found))
        one = port_types.by_port(found)[('deviceoutput', self.out(18).pk)][0]
        self.assertEqual((one.port_type, one.transport), ('aes', 'analog'))
        self.assertEqual(one.port_note, 'Linked as Analog, but this is an AES port')

    def test_nothing_in_another_project_is_read(self):
        self.type_ports()
        self.set_label(self.aes(4), 'Foldback · Y001 Out 5')
        other = self.make_project('other')
        self.assertEqual(port_types.mismatches(other.pk), [])
        self.assertEqual(port_types.mismatches(None), [])


# -- 4-wire --------------------------------------------------------------------

class FourWireTests(_Rig, TestCase):
    """A 4-wire port is an analog jack: its lists hold Analog and untyped
    I/O ports; a link on an AES port warns."""

    def setUp(self):
        super().setUp()
        self.arc = make_comm(self.project, 'Arcadia')
        self.box.outputs.filter(output_number__in=(1, 17)).update(port_type='aes')
        self.box.outputs.filter(output_number=2).update(port_type='analog')
        self.box.inputs.filter(input_number=1).update(port_type='aes')
        self.box.inputs.filter(input_number=2).update(port_type='analog')

    def lists(self):
        return comm_patch.listing(comm_patch.all_sources(self.arc))

    def test_the_4w_lists_hold_analog_then_untyped_ports(self):
        lists = self.lists()
        recv, send = lists[comm_patch.RECV], lists[comm_patch.SEND]
        self.assertEqual(recv[0], 'Right · Y001 Out 2')
        self.assertNotIn('Left · Y001 Out 1', recv)
        self.assertNotIn('Left · Y001 Out 17', recv)
        self.assertEqual(len(recv), 24 - 2)
        self.assertEqual(send[0], 'Y001 In 2')
        self.assertNotIn('Y001 In 1', send)
        self.assertEqual(len(send), 8 - 1)

    def test_the_dante_lists_hold_every_port(self):
        lists = self.lists()
        self.assertIn('Left · Y001 Out 1', lists[comm_patch.DOUT])
        self.assertIn('Y001 In 1', lists[comm_patch.DIN])
        self.assertEqual(len(lists[comm_patch.DOUT]), 24)

    def test_a_hidden_entry_still_links_when_typed(self):
        entries = comm_patch.picker(comm_patch.all_sources(self.arc))
        self.assertIn('Left · Y001 Out 1', entries[comm_patch.RECV])
        self.assertIn('Y001 In 1', entries[comm_patch.SEND])

    def test_a_4w_link_on_an_aes_port_warns_a_dante_link_never(self):
        port = CommPort.objects.get(device=self.arc, kind=CommPort.FOUR_WIRE, number=1)
        self.link(port, self.out(1), 'analog')                       # an AES output -> 4W receive
        self.link(self.inp(1), port, 'analog')                       # 4W send -> an AES input
        dante_out = DeviceOutput.objects.get(device=self.arc, output_number=1)
        self.link(self.out(17), dante_out, 'dante')                  # Dante: never a jack type
        details = sorted(w['detail'] for w in self.type_warnings())
        self.assertEqual(details, [
            'In 1 is an AES port, linked as Analog to 4W 1',
            'Out 1 (Left) is an AES port, linked as Analog to 4W 1'])
        self.assertEqual(len(port_types.mismatches(self.project.pk)), 2)
        page = comm_patch.build(self.arc)
        self.assertEqual(sorted(w for w in page.warnings), [
            '4W 1: That is an AES port; a 4-wire is analog.',
            '4W 1: That is an AES port; a 4-wire is analog.'])


class CommDeviceTests(_Rig, TestCase):
    """A comm device's DeviceInput / DeviceOutput rows are Dante channels,
    not jacks: its page offers no port type, and saving it sets none."""

    def setUp(self):
        super().setUp()
        self.arc = make_comm(self.project, 'Arcadia')

    def types(self):
        return (list(DeviceInput.objects.filter(device=self.arc).order_by('input_number')
                     .values_list('port_type', flat=True)),
                list(DeviceOutput.objects.filter(device=self.arc).order_by('output_number')
                     .values_list('port_type', flat=True)))

    def post(self, **extra):
        arc = self.arc
        data = {'name': arc.name, 'location': '', 'input_count': arc.input_count,
                'output_count': arc.output_count, 'four_wire_count': arc.four_wire_count,
                'two_wire_count': arc.two_wire_count, 'dante_network': arc.dante_network,
                'primary_ip_address': '', 'secondary_ip_address': '',
                comm_patch.PRESENT: '1', '_continue': '1'}
        page = comm_patch.build(arc)
        for row in page.din + page.dout + page.four_wire + page.two_wire:
            for cell in row.cells.values():
                data[cell.name] = cell.value
        data.update(extra)
        return self.client.post(self.device_url(self.arc), data)

    def test_the_page_has_no_type_select_range_tool_or_layout(self):
        for url in (self.device_url(self.arc),
                    reverse('admin:planner_device_add') + '?kind=comm'):
            html = self.client.get(url).content.decode()
            self.assertIn('Dante network', html)
            for absent in ('ss-port-type', 'ss-type-range', 'port_layout',
                           'Fill port types from'):
                self.assertNotIn(absent, html, f'{absent} on {url}')

    def test_saving_it_leaves_every_port_untyped(self):
        self.assertEqual(self.types(), ([None] * 4, [None] * 4))
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.types(), ([None] * 4, [None] * 4))
        # More channels: the new rows are untyped too.
        self.arc.input_count = self.arc.output_count = 6
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.types(), ([None] * 6, [None] * 6))

    def test_a_post_that_carries_types_or_a_layout_sets_nothing(self):
        r = self.post(**{'port_layout': 'rio3224', 'outputs-0-port_type': 'aes',
                         'inputs-0-port_type': 'analog', 'outputs-TOTAL_FORMS': '4',
                         'outputs-INITIAL_FORMS': '4', 'inputs-TOTAL_FORMS': '4',
                         'inputs-INITIAL_FORMS': '4'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.types(), ([None] * 4, [None] * 4))

    def test_saving_it_does_not_touch_a_type_already_on_a_row(self):
        # Nothing in the app sets one; a row that has one keeps it.
        DeviceOutput.objects.filter(device=self.arc, output_number=2).update(port_type='aes')
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(self.types(), ([None] * 4, [None, 'aes', None, None]))

    def test_an_io_device_is_unchanged_by_this(self):
        html = self.client.get(self.device_url()).content.decode()
        self.assertEqual(html.count('class="ss-port-type"'), 24 + 8)


# -- the device page -----------------------------------------------------------

@override_settings(STORAGES=PLAIN_STATIC)
class DevicePageTests(_Rig, TestCase):

    def test_the_page_has_a_select_per_port_and_the_range_tools(self):
        html = self.client.get(self.device_url()).content.decode()
        self.assertEqual(html.count('class="ss-port-type"'), 24 + 8)
        self.assertEqual(html.count('class="ss-type-range"'), 2)
        self.assertIn('<option value="" selected>Not set</option>', html)
        self.assertIn('admin/js/port_types.js', html)
        self.assertIn('Fill port types from', html)
        self.assertEqual(html.count('title="Port type: Analog, AES3 or AVB. '
                                    'Not set = offered to every input."'), 24 + 8)
        self.assertIn('<option value="aes">AES</option>', html)       # stored value: 'aes'

    def test_setting_a_type_and_not_set_through_a_real_post(self):
        r = self.post_device(**{'outputs-16-port_type': 'aes', 'inputs-0-port_type': 'analog'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertEqual(self.out(17).port_type, 'aes')
        self.assertEqual(self.inp(1).port_type, 'analog')
        self.assertEqual(DeviceOutput.objects.filter(device=self.box,
                                                     port_type__isnull=True).count(), 23)
        # "Not set" posts '' and is stored as NULL, never '' (the constraint
        # would turn that into a 500).
        r = self.post_device(**{'outputs-16-port_type': '', 'inputs-0-port_type': ''})
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertIsNone(self.out(17).port_type)
        self.assertIsNone(self.inp(1).port_type)
        self.assertFalse(DeviceOutput.objects.filter(port_type='').exists())
        self.assertFalse(DeviceInput.objects.filter(port_type='').exists())

    def test_a_whole_range_set_to_not_set_saves_as_null(self):
        """What the range tool posts after "Not set" over Out 17-24."""
        self.type_ports()
        r = self.post_device(**{f'outputs-{i}-port_type': '' for i in range(16, 24)})
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertEqual(
            list(self.box.outputs.order_by('output_number').values_list('port_type', flat=True)),
            ['analog'] * 16 + [None] * 8)

    def test_a_post_without_the_field_leaves_the_type_alone(self):
        """A page opened before this shipped posts no port_type: that is
        not "Not set"."""
        self.type_ports()
        r = self.post_device(**{f'outputs-{i}-port_type': None for i in range(24)},
                             **{'outputs-0-signal_name': 'Renamed'})
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertEqual(self.out(1).signal_name, 'Renamed')
        self.assertEqual(self.out(1).port_type, 'analog')
        self.assertEqual(self.out(24).port_type, 'aes')

    def test_an_unknown_type_is_a_form_error_not_a_crash(self):
        r = self.post_device(**{'outputs-0-port_type': 'dante'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.redirect_chain, [])
        self.assertIsNone(self.out(1).port_type)

    def test_a_viewer_sees_the_types_and_cannot_change_them(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        from django.core.management import call_command

        from planner.models import ProjectMember, UserProfile
        call_command('setup_user_groups', stdout=open('/dev/null', 'w'))
        self.type_ports()
        viewer = get_user_model().objects.create_user('viewer1', password='pw', is_staff=True)
        UserProfile.objects.update_or_create(user=viewer, defaults={'account_type': 'free'})
        viewer.groups.add(Group.objects.get(name='Viewer'))
        ProjectMember.objects.create(user=viewer, project=self.project, role='viewer',
                                     invited_by=self.user)
        self.client.force_login(viewer)
        session = self.client.session
        session['current_project_id'] = self.project.pk
        session.save()
        r = self.client.get(self.device_url())
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertNotIn('class="ss-type-range"', html)
        self.assertNotIn('Fill port types from', html)
        self.assertIn('<option value="aes" selected>AES</option>', html)


# -- layouts -------------------------------------------------------------------

class LayoutTests(_Rig, TestCase):

    def test_each_layout(self):
        expect = {
            'rio3224': (['analog'] * 32, ['analog'] * 16 + ['aes'] * 8),
            'rio1608': (['analog'] * 16, ['analog'] * 8),
            'ri8': (['analog'] * 8, []),
            'ro8': ([], ['analog'] * 8),
        }
        self.assertEqual(set(port_layouts.LAYOUTS), set(expect))
        for key, (ins, outs) in expect.items():
            with self.subTest(layout=key):
                layout = port_layouts.LAYOUTS[key]
                self.assertEqual((layout.input_count, layout.output_count), (len(ins), len(outs)))
                box = make_box(self.project, key, ins=len(ins), outs=len(outs), names={})
                result = port_layouts.apply(box, key)
                self.assertEqual(result.messages, ())
                self.assertEqual(result.filled, len(ins) + len(outs))
                self.assertEqual(list(box.inputs.order_by('input_number')
                                      .values_list('port_type', flat=True)), ins)
                self.assertEqual(list(box.outputs.order_by('output_number')
                                      .values_list('port_type', flat=True)), outs)

    def test_match_reads_each_verified_spelling(self):
        for name, key in (
                ('Rio3224', 'rio3224'), ('Rio3224-D', 'rio3224'), ('Rio3224-D2', 'rio3224'),
                ('RIO 3224 D2', 'rio3224'), ('rio3224d2', 'rio3224'), ('rio3224-d', 'rio3224'),
                ('SL Rio3224-D2', 'rio3224'), ('Rio3224 SL', 'rio3224'), ('Rio3224_D2 #2', 'rio3224'),
                ('Rio1608', 'rio1608'), ('Rio1608-D', 'rio1608'), ('RIO1608-D2', 'rio1608'),
                ('rio 1608 d2', 'rio1608'),
                ('Ri8-D', 'ri8'), ('RI8D', 'ri8'), ('Ri8', 'ri8'),
                ('Ro8-D', 'ro8'), ('ro8 d', 'ro8'), ('Amp room Ro8-D', 'ro8')):
            with self.subTest(name=name):
                layout = port_layouts.match(name)
                self.assertIsNotNone(layout, name)
                self.assertEqual(layout.key, key)

    def test_match_never_borrows_an_unverified_generations_layout(self):
        for name in ('Rio3224-D3', 'RIO 3224 D3', 'rio3224d3', 'Rio1608-D3', 'Rio3224-D4',
                     'Ri8-D2', 'Ro8-D2', 'Tio1608-D', 'Tio1608-D2', 'RSio64-D', 'Y001',
                     'Stage Box', 'Euro8', 'Trio3224', '', None):
            with self.subTest(name=name):
                self.assertIsNone(port_layouts.match(name))

    def test_apply_fills_only_untyped_ports_and_is_idempotent(self):
        self.box.outputs.filter(output_number=3).update(port_type='aes')      # by hand
        self.box.outputs.filter(output_number=20).update(port_type='aes')     # by hand, as the layout
        first = port_layouts.apply(self.box, 'rio3224')
        self.assertEqual((first.filled, first.kept), (8 + 22, 1))
        self.assertEqual(self.out(3).port_type, 'aes')                        # never overwritten
        types = list(self.box.outputs.order_by('output_number')
                     .values_list('port_type', flat=True))
        self.assertEqual(types, ['analog', 'analog', 'aes'] + ['analog'] * 13 + ['aes'] * 8)
        second = port_layouts.apply(self.box, 'rio3224')
        self.assertEqual((second.filled, second.kept), (0, 1))
        self.assertEqual(list(self.box.outputs.order_by('output_number')
                              .values_list('port_type', flat=True)), types)

    def test_apply_changes_no_link(self):
        self.set_label(self.aes(4), 'Foldback · Y001 Out 5')
        before = self.snapshot()
        port_layouts.apply(self.box, 'rio3224')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.type_warnings()), 1)

    def test_a_device_with_fewer_ports_than_the_layout_is_told_which(self):
        small = make_box(self.project, 'Small', ins=32, outs=16, names={})
        result = port_layouts.apply(small, 'rio3224')
        self.assertEqual(result.messages, (
            'The Yamaha Rio3224 (-D, -D2) layout covers 24 outputs; this device has 16: '
            'outputs 17–24 of the layout had no port to set.',))
        self.assertEqual(result.filled, 32 + 16)

    def test_a_device_with_more_ports_than_the_layout_is_told_which(self):
        big = make_box(self.project, 'Big', ins=33, outs=24, names={})
        result = port_layouts.apply(big, 'rio3224')
        self.assertEqual(result.messages, (
            'The Yamaha Rio3224 (-D, -D2) layout covers 32 inputs; this device has 33: '
            'input 33 was left as it is.',))
        self.assertIsNone(self.inp(33, big).port_type)

    def test_a_layout_with_no_outputs_says_so_on_a_device_that_has_some(self):
        result = port_layouts.apply(self.box, 'ri8')
        self.assertEqual(result.messages, (
            'The Yamaha Ri8-D layout covers 0 outputs; this device has 24: '
            'outputs 1–24 were left as they are.',))
        self.assertFalse(self.box.outputs.exclude(port_type__isnull=True).exists())


@override_settings(STORAGES=PLAIN_STATIC)
class LayoutPageTests(_Rig, TestCase):

    def test_choosing_a_layout_on_the_page_fills_and_reports(self):
        r = self.post_device(port_layout='rio3224')
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertEqual(self.out(20).port_type, 'aes')
        self.assertEqual(self.out(5).port_type, 'analog')
        texts = self.messages(r)
        self.assertIn('Yamaha Rio3224 (-D, -D2): set the type of 32 ports.', texts)
        self.assertIn('The Yamaha Rio3224 (-D, -D2) layout covers 32 inputs; this device has 8: '
                      'inputs 9–32 of the layout had no port to set.', texts)
        self.assertContains(r, 'layout covers 32 inputs; this device has 8')

    def test_a_type_set_in_the_same_save_wins_over_the_layout(self):
        r = self.post_device(port_layout='rio3224', **{'outputs-0-port_type': 'aes'})
        self.assertEqual(r.redirect_chain[0][1], 302)
        self.assertEqual(self.out(1).port_type, 'aes')
        self.assertIn('1 port already had a different type and was not changed.',
                      ' '.join(self.messages(r)))

    def test_no_layout_no_change_and_nothing_is_preselected(self):
        named = make_box(self.project, 'SL Rio3224-D2', names={})
        page = self.client.get(self.device_url(named))
        form = page.context['adminform'].form
        self.assertEqual(form['port_layout'].value(), None)
        self.assertContains(page, 'name suggests Yamaha Rio3224 (-D, -D2).')
        self.post_device(named)
        self.assertFalse(named.outputs.exclude(port_type__isnull=True).exists())
        # An unverified generation suggests nothing.
        d3 = make_box(self.project, 'Rio3224-D3', names={})
        self.assertNotContains(self.client.get(self.device_url(d3)), 'name suggests')

    def test_adding_a_device_from_a_layout_takes_its_counts_and_types(self):
        r = self.client.post(reverse('admin:planner_device_add'), {
            'name': 'New Rio', 'input_count': 0, 'output_count': 0, 'port_layout': 'rio3224',
            'inputs-TOTAL_FORMS': 0, 'inputs-INITIAL_FORMS': 0,
            'outputs-TOTAL_FORMS': 0, 'outputs-INITIAL_FORMS': 0}, follow=True)
        self.assertEqual(r.redirect_chain[0][1], 302)
        box = Device.objects.get(name='New Rio')
        self.assertEqual((box.input_count, box.output_count), (32, 24))
        self.assertEqual(list(box.outputs.order_by('output_number')
                              .values_list('port_type', flat=True)),
                         ['analog'] * 16 + ['aes'] * 8)
        self.assertEqual(box.inputs.filter(port_type='analog').count(), 32)
        self.assertEqual([m for m in self.messages(r) if 'layout covers' in m], [])

    def test_adding_with_counts_of_its_own_keeps_them_and_says_what_was_left(self):
        r = self.client.post(reverse('admin:planner_device_add'), {
            'name': 'Half Rio', 'input_count': 16, 'output_count': 16, 'port_layout': 'rio3224',
            'inputs-TOTAL_FORMS': 0, 'inputs-INITIAL_FORMS': 0,
            'outputs-TOTAL_FORMS': 0, 'outputs-INITIAL_FORMS': 0}, follow=True)
        box = Device.objects.get(name='Half Rio')
        self.assertEqual((box.input_count, box.output_count), (16, 16))
        self.assertEqual(box.outputs.filter(port_type='analog').count(), 16)
        texts = ' '.join(self.messages(r))
        self.assertIn('covers 24 outputs; this device has 16', texts)
        self.assertIn('covers 32 inputs; this device has 16', texts)


# -- the migration ---------------------------------------------------------------

@unittest.skipIf(type(getattr(settings, 'MIGRATION_MODULES', None)).__name__ == '_DisableMigrations',
                 'needs real migrations: run in the plain suite')
class MigrationTests(TransactionTestCase):
    """0243 adds the column and nothing else: every port NULL, every link
    as it was."""

    before = [('planner', '0242_source_hardware_owner')]
    after = [('planner', '0243_device_port_type')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_ports_come_out_untyped_and_a_link_survives(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        executor.loader.build_graph()
        apps = executor.loader.project_state(self.before).apps
        User = apps.get_model('auth', 'User')
        Project = apps.get_model('planner', 'Project')
        OldDevice = apps.get_model('planner', 'Device')
        OldOutput = apps.get_model('planner', 'DeviceOutput')
        OldInput = apps.get_model('planner', 'DeviceInput')
        OldConnection = apps.get_model('planner', 'Connection')
        CT = apps.get_model('contenttypes', 'ContentType')
        self.assertNotIn('port_type', [f.name for f in OldOutput._meta.get_fields()])
        project = Project.objects.create(name='mig', owner=User.objects.create(username='mig'))
        box = OldDevice.objects.create(project=project, name='Y001', output_count=5)
        out = OldOutput.objects.create(device=box, output_number=5, signal_name='Foldback')
        inp = OldInput.objects.create(device=box, input_number=1, signal_name='')
        out_ct, _ = CT.objects.get_or_create(app_label='planner', model='deviceoutput')
        in_ct, _ = CT.objects.get_or_create(app_label='planner', model='p1input')
        link = OldConnection.objects.create(project=project, from_ct=out_ct, from_id=out.pk,
                                            to_ct=in_ct, to_id=999, transport='aes')
        row = list(OldConnection.objects.filter(pk=link.pk).values())

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        apps = executor.loader.project_state(self.after).apps
        NewOutput = apps.get_model('planner', 'DeviceOutput')
        NewInput = apps.get_model('planner', 'DeviceInput')
        self.assertIsNone(NewOutput.objects.get(pk=out.pk).port_type)
        self.assertIsNone(NewInput.objects.get(pk=inp.pk).port_type)
        self.assertEqual(NewOutput.objects.exclude(port_type__isnull=True).count(), 0)
        self.assertEqual(
            list(apps.get_model('planner', 'Connection').objects.filter(pk=link.pk).values()), row)
        # Retyped after the migration: still there, still the same row.
        NewOutput.objects.filter(pk=out.pk).update(port_type='analog')
        self.assertEqual(
            list(apps.get_model('planner', 'Connection').objects.filter(pk=link.pk).values()), row)
