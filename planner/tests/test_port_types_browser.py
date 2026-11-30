"""Port types in a real browser (issue #240): the pickers' order and filter,
the hand-typed override and its warning, the device page's range tool, the
grid at iPad widths, and a port name made of markup.

Skipped unless asked for (needs Playwright and Chromium)::

    SS_BROWSER_TESTS=1 python manage.py test \\
        planner.tests.test_port_types_browser \\
        --settings=audiopatch.test_settings

Add ``SS_BROWSER_SHOTS=<dir>`` to keep a screenshot of each page.
"""
import os
import unittest

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from planner.models import Connection, DeviceOutput
from planner.tests.test_port_types import HOSTILE, PLAIN_STATIC, _Rig

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

ENABLED = bool(os.environ.get('SS_BROWSER_TESTS')) and sync_playwright is not None


@unittest.skipUnless(ENABLED, 'set SS_BROWSER_TESTS=1 (needs playwright + browsers)')
@override_settings(STORAGES=PLAIN_STATIC)
class PortTypeBrowserTests(_Rig, StaticLiveServerTestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')  # sync Playwright
        super().setUpClass()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        super().tearDownClass()

    def open(self, path, viewport=(1440, 900)):
        context = self.browser.new_context(
            viewport={'width': viewport[0], 'height': viewport[1]})
        context.add_cookies([{'name': 'sessionid', 'value': self.client.cookies['sessionid'].value,
                              'url': self.live_server_url}])
        self.addCleanup(context.close)
        page = context.new_page()
        self.errors, self.dialogs = [], []
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        page.on('dialog', lambda d: (self.dialogs.append(d.message), d.dismiss()))
        page.goto(self.live_server_url + path)
        page.wait_for_load_state('networkidle')
        return page

    def shot(self, page, name):
        where = os.environ.get('SS_BROWSER_SHOTS')
        if where:
            page.screenshot(path=os.path.join(where, f'port_types_{name}.png'), full_page=True)

    def save(self, page):
        page.click('input[name="_continue"]')
        page.wait_for_load_state('networkidle')

    def p1_url(self):
        return reverse('admin:planner_p1processor_change', args=[self.sl.p1_config.pk])

    def field(self, port):
        return (f'td.proc-input-cell:has(.proc-link-btn[data-input-id="{port.pk}"]) '
                '.label-field input')

    def rows(self, page, port):
        """The open picker of ``port``: its rows as shown, in order."""
        page.fill(self.field(port), '')
        page.locator('.combobox-panel .combobox-opt:visible').first.wait_for()
        return page.locator('.combobox-panel .combobox-opt:visible').all_text_contents()

    def no_markup(self, page, what):
        page.wait_for_timeout(300)                     # an <img src=x> errors at once
        self.assertEqual(self.dialogs, [], f'{what}: a dialog was raised')
        self.assertEqual(page.evaluate("document.querySelectorAll('img[src=\"x\"]').length"), 0,
                         f'{what}: the name became an <img>')
        self.assertEqual(self.errors, [], what)

    # -- the processor page's picker -------------------------------------------

    def test_an_aes_input_is_offered_the_aes_outputs_first_and_no_analog_one(self):
        self.type_ports()
        page = self.open(self.p1_url())
        aes = self.rows(page, self.aes(4))
        self.assertEqual(aes[:4], ['Left · Y001 Out 17 · AES', 'Right · Y001 Out 18 · AES',
                                   'Sub · Y001 Out 19 · AES', 'Foldback · Y001 Out 20 · AES'])
        self.assertEqual([r for r in aes if r.startswith('Foldback')],
                         ['Foldback · Y001 Out 20 · AES'])
        self.assertEqual([r for r in aes if 'Out 5' in r or r.endswith('· Analog')], [])
        self.shot(page, 'aes_picker')
        page.keyboard.press('Escape')
        analog = self.rows(page, self.analog(1))
        self.assertEqual([r for r in analog if r.startswith('Foldback')],
                         ['Foldback · Y001 Out 5 · Analog'])
        # The type is a tag on the row, never part of what is stored.
        page.keyboard.press('Escape')
        self.rows(page, self.aes(4))
        page.locator('.combobox-panel .combobox-opt:visible',
                     has_text='Foldback · Y001 Out 20').first.dispatch_event('mousedown')
        self.assertEqual(page.input_value(self.field(self.aes(4))), 'Foldback · Y001 Out 20')
        self.save(page)
        conn = Connection.objects.get()
        self.assertEqual(conn.from_id, self.out(20).pk)
        self.assertEqual(page.locator('.proc-type-note').count(), 0)
        self.assertEqual(self.errors, [])

    def test_untyped_ports_are_listed_for_both_with_no_tag(self):
        page = self.open(self.p1_url())
        aes = self.rows(page, self.aes(4))
        self.assertEqual([r for r in aes if r.startswith('Foldback')],
                         ['Foldback · Y001 Out 5', 'Foldback · Y001 Out 20'])
        self.assertEqual(len(aes), 24)

    def test_typing_a_hidden_entry_by_hand_links_and_shows_the_warning(self):
        self.type_ports()
        page = self.open(self.p1_url())
        page.fill(self.field(self.aes(4)), 'Foldback · Y001 Out 5')
        page.keyboard.press('Escape')
        self.save(page)
        self.assertEqual(Connection.objects.get().from_id, self.out(5).pk)
        note = page.locator('.proc-type-note')
        self.assertEqual(note.all_inner_texts(), ['Linked to an Analog output, not AES'])
        self.assertTrue(note.first.is_visible())
        self.shot(page, 'processor_warning')
        wiring = self.open(reverse('planner:wiring_diagram'))
        self.assertIn('Port type does not match the link: Y001 → SL P1, '
                      '“Out 5 (Foldback) is an Analog port, linked as AES to AES 4”',
                      ' '.join(wiring.locator('.wd-warnings li').all_inner_texts()))
        self.shot(wiring, 'wiring_warning')
        # Unlinking takes the note with it; the text stays.
        page.click(f'.proc-link-btn[data-input-id="{self.aes(4).pk}"]')
        page.click('#proc-link-unlink')
        page.wait_for_function("document.querySelectorAll('.proc-type-note').length === 0")
        self.assertFalse(Connection.objects.exists())
        self.assertEqual(self.errors, [])

    # -- the amp rack view -----------------------------------------------------

    def test_the_rack_view_lists_filter_and_a_hand_typed_entry_turns_amber(self):
        self.type_ports()
        ch = self.amp('Amp 1').channels.get(channel_number=1)
        page = self.open(reverse('admin:planner_amp_changelist'))
        lists = page.evaluate("""() => Object.fromEntries(['aes', 'analog'].map(k => [k,
            [...document.getElementById('amp-' + k + '-input-options').options].map(o => o.value)]))""")
        self.assertEqual([t for t in lists['aes'] if t.startswith('Foldback')],
                         ['Foldback · Y001 Out 20'])
        self.assertEqual([t for t in lists['analog'] if t.startswith('Foldback')],
                         ['Foldback · Y001 Out 5'])
        self.assertEqual([t for t in lists['aes'] if 'Y001' in t][:2],
                         ['Left · Y001 Out 17', 'Right · Y001 Out 18'])
        box = f'input.amp-cell-input[data-channel-id="{ch.pk}"][data-field="aes_input"]'
        cell = f'td.amp-input-cell:has({box})'
        page.fill(box, 'Foldback · Y001 Out 5')
        page.dispatch_event(box, 'change')
        page.wait_for_selector(cell + '.linked.mismatch')
        button = page.locator(cell + ' .amp-link-btn')
        self.assertEqual(button.get_attribute('title'),
                         'Linked to Foldback · Y001 Out 5: an Analog output, not AES')
        self.assertIn('mismatch', button.get_attribute('class'))
        self.assertEqual(Connection.objects.get().from_id, self.out(5).pk)
        self.shot(page, 'rack_warning')
        # The right one clears it without a reload.
        page.fill(box, 'Foldback · Y001 Out 20')
        page.dispatch_event(box, 'change')
        page.wait_for_selector(cell + '.linked:not(.mismatch)')
        self.assertEqual(button.get_attribute('title'), 'Linked to Foldback · Y001 Out 20')
        # ... and the amber survives a reload.
        page.fill(box, 'Foldback · Y001 Out 5')
        page.dispatch_event(box, 'change')
        page.wait_for_selector(cell + '.linked.mismatch')
        page.reload()
        page.wait_for_load_state('networkidle')
        self.assertEqual(page.locator(cell + '.linked.mismatch').count(), 1)
        self.assertEqual(self.errors, [])

    # -- the device page -------------------------------------------------------

    def tool(self, page, side):
        return page.locator(f'.ss-type-range[data-side="{side}"]')

    def set_range(self, page, side, first, last, value):
        tool = self.tool(page, side)
        tool.locator('.ss-type-from').fill(str(first))
        tool.locator('.ss-type-to').fill(str(last))
        tool.locator('.ss-type-value').select_option(value)
        tool.locator('.ss-type-set').click()
        return tool.locator('.ss-type-range-msg')

    def selected(self, page, side):
        return page.eval_on_selector_all(
            f'.device-{side}-cell select.ss-port-type', 'els => els.map(e => e.value)')

    def test_the_range_tool_sets_a_run_and_refuses_one_past_the_last_port(self):
        page = self.open(self.device_url())
        message = self.set_range(page, 'output', 17, 24, 'aes')
        self.assertEqual(message.inner_text(), 'Out 17–24 set to AES. Save to keep it.')
        self.assertEqual(self.selected(page, 'output'), [''] * 16 + ['aes'] * 8)
        self.assertEqual(self.selected(page, 'input'), [''] * 8)        # the other grid: untouched

        # Past the last port: said in words, nothing set, nothing skipped.
        message = self.set_range(page, 'output', 20, 30, 'analog')
        self.assertEqual(message.inner_text(),
                         'Out 20–30 is outside this device: it has 24 outputs (Out 1–24). '
                         'Nothing was set.')
        self.assertIn('error', message.get_attribute('class'))
        self.assertTrue(message.is_visible())
        self.assertEqual(self.selected(page, 'output'), [''] * 16 + ['aes'] * 8)
        for first, last, said in ((0, 4, 'Out 0–4 is outside this device'),
                                  (9, 3, 'The first port (9) is after the last (3)'),
                                  ('', 4, 'Enter the first and the last port number')):
            message = self.set_range(page, 'output', first, last, 'analog')
            self.assertIn(said, message.inner_text())
            self.assertIn('Nothing was set.', message.inner_text())
        self.assertEqual(self.selected(page, 'output'), [''] * 16 + ['aes'] * 8)
        self.shot(page, 'range_refused')

        self.set_range(page, 'output', 1, 16, 'analog')
        message = self.set_range(page, 'input', 3, 3, 'analog')
        self.assertEqual(message.inner_text(), 'In 3 set to Analog. Save to keep it.')
        self.save(page)
        self.assertEqual(page.locator('.errornote').count(), 0)
        types = list(DeviceOutput.objects.filter(device=self.box).order_by('output_number')
                     .values_list('port_type', flat=True))
        self.assertEqual(types, ['analog'] * 16 + ['aes'] * 8)
        self.assertEqual(self.inp(3).port_type, 'analog')
        self.assertEqual(self.selected(page, 'output'), ['analog'] * 16 + ['aes'] * 8)

        # "Not set" over a run saves as no type (NULL), and the page comes back.
        message = self.set_range(page, 'output', 17, 24, '')
        self.assertEqual(message.inner_text(), 'Out 17–24 set to Not set. Save to keep it.')
        self.save(page)
        self.assertEqual(page.locator('.errornote').count(), 0)
        self.assertEqual(page.title().split(' — ')[0], 'Y001')
        self.assertEqual(DeviceOutput.objects.filter(device=self.box, port_type__isnull=True).count(), 8)
        self.assertFalse(DeviceOutput.objects.filter(port_type='').exists())
        self.assertEqual(self.errors, [])

    def test_enter_in_the_range_boxes_does_not_submit_the_device_form(self):
        page = self.open(self.device_url())
        tool = self.tool(page, 'output')
        tool.locator('.ss-type-from').fill('1')
        tool.locator('.ss-type-to').fill('2')
        tool.locator('.ss-type-value').select_option('aes')
        url = page.url
        tool.locator('.ss-type-to').press('Enter')
        page.wait_for_timeout(300)
        self.assertEqual(page.url, url)
        self.assertEqual(self.selected(page, 'output')[:3], ['aes', 'aes', ''])
        self.assertFalse(DeviceOutput.objects.exclude(port_type__isnull=True).exists())

    def test_a_layout_with_the_wrong_port_count_says_so_on_the_page(self):
        page = self.open(self.device_url())
        page.select_option('#id_port_layout', 'rio3224')
        self.save(page)
        said = ' '.join(page.locator('ul.messagelist li').all_inner_texts())
        self.assertIn('layout covers 32 inputs; this device has 8', said)
        self.assertIn('set the type of 32 ports', said)
        self.assertEqual(self.selected(page, 'output'), ['analog'] * 16 + ['aes'] * 8)
        self.assertEqual(page.input_value('#id_port_layout'), '')       # never sticks
        self.shot(page, 'layout_message')

    def test_the_grid_stays_readable_at_ipad_widths(self):
        """The type select sits under the port's name (its source). It must
        add a row and no width: the name field is exactly as wide as it is
        without the select, the select stays inside its cell under the name,
        its text is not cut off, and the page does not scroll sideways.

        The floors are what main gives: landscape (1024) a 72px name field;
        portrait (768) only 40px, because the sidebar takes the rest -- as
        narrow as before this change, and no narrower."""
        self.type_ports()
        self.box.outputs.filter(output_number=1).update(signal_name='Wireless Handheld 12')
        for width, height, floor in ((1024, 768, 70), (768, 1024, 40)):
            with self.subTest(width=width):
                page = self.open(self.device_url(), viewport=(width, height))
                self.shot(page, f'grid_{width}')
                for side in ('input', 'output'):
                    sizes = page.evaluate("""side => [...document.querySelectorAll(
                        '.device-' + side + '-cell')].map(cell => {
                          const name = cell.querySelector('input[type=text]').getBoundingClientRect();
                          const select = cell.querySelector('select.ss-port-type');
                          const type = select.getBoundingClientRect();
                          const box = cell.getBoundingClientRect();
                          const style = getComputedStyle(select);
                          const probe = document.createElement('span');
                          probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;'
                            + 'font:' + style.font;
                          probe.textContent = select.options[select.selectedIndex].textContent;
                          document.body.appendChild(probe);
                          const text = probe.getBoundingClientRect().width;
                          probe.remove();
                          const room = select.clientWidth - parseFloat(style.paddingLeft)
                            - parseFloat(style.paddingRight)
                            - (style.appearance === 'none' ? 0 : 16);
                          return {name: name.width, nameH: name.height, type: type.width,
                                  typeH: type.height, text: text, room: room,
                                  shown: getComputedStyle(cell.querySelector('input[type=text]')).visibility,
                                  inside: type.right <= box.right + 0.5
                                  && type.left >= box.left - 0.5 && name.right <= box.right + 0.5,
                                  below: type.top >= name.bottom - 0.5};
                        })""", side)
                    self.assertEqual(len(sizes), 24 if side == 'output' else 8)
                    for n, size in enumerate(sizes, 1):
                        where = f'{side} {n} at {width}: {size}'
                        self.assertGreaterEqual(size['name'], floor, where)
                        self.assertGreaterEqual(size['nameH'], 18, where)
                        self.assertEqual(size['shown'], 'visible', where)
                        self.assertGreaterEqual(size['typeH'], 14, where)
                        self.assertTrue(size['inside'], 'overflows its cell: ' + where)
                        self.assertTrue(size['below'], 'overlaps the name: ' + where)
                        self.assertLessEqual(size['text'], size['room'] + 0.5,
                                             'the type is cut off: ' + where)
                    self.assertLessEqual(max(s['name'] for s in sizes) - min(s['name'] for s in sizes), 1)
                self.assertEqual(page.locator('.device-output-cell').first.locator(
                    'input[type=text]').input_value(), 'Wireless Handheld 12')
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
                # Take the feature out of the page: nothing gets wider.
                widths = page.evaluate("""() => {
                    const measure = () => ['input', 'output'].map(side => document.querySelector(
                        '.device-' + side + '-cell input[type=text]').getBoundingClientRect().width);
                    const before = measure();
                    document.querySelectorAll('select.ss-port-type, .ss-type-range')
                        .forEach(e => e.remove());
                    return [before, measure()];
                }""")
                for with_types, without in zip(*widths):
                    self.assertAlmostEqual(with_types, without, delta=0.5)
                self.assertEqual(self.errors, [])

    # -- a port name made of markup ---------------------------------------------

    def test_a_port_name_of_markup_is_text_everywhere_it_shows(self):
        self.type_ports()
        self.box.outputs.filter(output_number__in=(5, 20)).update(signal_name=HOSTILE)
        entry = f'{HOSTILE} · Y001 Out 5'
        self.set_label(self.aes(4), entry)                  # typed by hand: a mismatch
        ch = self.amp_channel(self.amp('Amp 1'), 1, aes_input=entry)
        from planner.connections import amp_sources
        amp_sources.link_from_text(ch, 'aes_input')
        self.assertEqual(Connection.objects.count(), 2)

        page = self.open(self.p1_url())
        self.assertEqual(page.input_value(self.field(self.aes(4))), entry)
        self.assertEqual(page.locator('.proc-type-note').all_inner_texts(),
                         ['Linked to an Analog output, not AES'])
        rows = self.rows(page, self.aes(3))
        self.assertIn(f'{HOSTILE} · Y001 Out 20 · AES', rows)
        self.no_markup(page, 'processor picker')

        page = self.open(reverse('planner:wiring_diagram'))
        warnings = ' '.join(page.locator('.wd-warnings li').all_inner_texts())
        self.assertIn(f'Out 5 ({HOSTILE}) is an Analog port, linked as AES to AES 4', warnings)
        self.no_markup(page, 'wiring warnings')

        page = self.open(self.device_url())
        self.assertEqual(page.locator('.ss-type-note').all_inner_texts(),
                         ['Linked as AES, but this is an Analog port'] * 2)
        self.no_markup(page, 'device page')

        page = self.open(reverse('admin:planner_amp_changelist'))
        button = page.locator('.amp-link-btn.mismatch')
        self.assertEqual(button.get_attribute('title'),
                         f'Linked to {entry}: an Analog output, not AES')
        box = f'input.amp-cell-input[data-channel-id="{ch.pk}"][data-field="aes_input"]'
        page.fill(box, f'{HOSTILE} · Y001 Out 20')
        page.dispatch_event(box, 'change')
        page.wait_for_selector(f'td.amp-input-cell:has({box}).linked:not(.mismatch)')
        page.fill(box, entry)
        page.dispatch_event(box, 'change')
        page.wait_for_selector(f'td.amp-input-cell:has({box}).linked.mismatch')
        self.no_markup(page, 'rack view')
