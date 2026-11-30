"""The print page's label stock picker, in a real browser.

Changing the stock reloads the page for that stock (the grid, the logo size
and what fits are worked out on the server), keeps the ticked sessions, and
is remembered in this browser. What the browser remembered is only ever used
if it is one of the page's own options.

Skipped unless asked for (needs Playwright and Chromium)::

    SS_BROWSER_TESTS=1 python manage.py test planner.tests.test_label_stock_browser \\
        --settings=audiopatch.test_settings

Add ``SS_BROWSER_SHOTS=<dir>`` to keep a screenshot of the page per stock.
"""
import datetime
import os
import unittest

from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from planner.tests.test_console_b_patch import PLAIN_STATIC

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

ENABLED = bool(os.environ.get('SS_BROWSER_TESTS')) and sync_playwright is not None
SHOTS = os.environ.get('SS_BROWSER_SHOTS')

NEW = 'OL1502WJ · 2" × 1.5" · 18 per sheet'
OLD = 'OL3016LP · 2" × 2" · 12 per sheet'

STATE = """() => ({
    stock: document.getElementById('mtp-root').dataset.stock,
    chip: document.getElementById('mtp-stock-chip').lastChild.textContent.trim(),
    picked: document.getElementById('mtp-stock').value,
    starts: document.querySelectorAll('.mtp-start-grid button').length,
    ticked: [...document.querySelectorAll('input[name="sessions"]:checked')].map(b => +b.value),
    alignment: document.getElementById('mtp-alignment').getAttribute('href'),
    download: document.getElementById('mtp-download').getAttribute('href'),
    remembered: localStorage.getItem('showstack.labelStock'),
    query: location.search,
})"""


@unittest.skipUnless(ENABLED, 'set SS_BROWSER_TESTS=1 (needs playwright + browsers)')
@override_settings(STORAGES=PLAIN_STATIC)
class LabelStockPickerBrowserTests(StaticLiveServerTestCase):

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

    def setUp(self):
        from planner.models import (
            MicAssignment, MicSession, Presenter, PresenterSlot, Project, ShowDay, UserProfile,
        )
        self.owner = User.objects.create_user('owner', 'o@example.com', 'pw', is_staff=True)
        UserProfile.objects.update_or_create(user=self.owner, defaults={'account_type': 'paid'})
        self.project = Project.objects.create(name='Main Show', owner=self.owner)
        day = ShowDay.objects.create(project=self.project, date=datetime.date(2026, 11, 3))
        self.keynote = MicSession.objects.create(day=day, name='Keynote', num_mics=4, order=0)
        self.panel = MicSession.objects.create(day=day, name='Panel', num_mics=4, order=1)
        for session, name in ((self.keynote, 'Ann Lee'), (self.panel, 'Bob Ray')):
            PresenterSlot.objects.create(
                assignment=MicAssignment.objects.get(session=session, rf_number=1),
                presenter=Presenter.objects.create(project=self.project, name=name), order=0)

        self.client.force_login(self.owner)
        session = self.client.session
        session['current_project_id'] = self.project.pk
        session.save()
        self.context = self.browser.new_context(viewport={'width': 1440, 'height': 1100})
        self.context.add_cookies([{'name': 'sessionid',
                                   'value': self.client.cookies['sessionid'].value,
                                   'url': self.live_server_url}])
        self.addCleanup(self.context.close)
        self.errors = []

    def open(self, query=''):
        page = self.context.new_page()
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        page.goto(self.live_server_url + reverse('planner:mic_tracker_print') + query)
        page.wait_for_load_state('networkidle')
        return page

    def shot(self, page, name):
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            page.screenshot(path=os.path.join(SHOTS, name + '.png'))

    def settle(self, page, stock):
        page.wait_for_function(
            "s => document.getElementById('mtp-root').dataset.stock === s"
            " && (document.getElementById('mtp-alignment').getAttribute('href') || '').includes('stock=' + s)",
            arg=stock)
        return page.evaluate(STATE)

    def test_changing_the_stock_reloads_for_it_and_keeps_the_ticked_sessions(self):
        page = self.open()
        state = self.settle(page, 'OL1502WJ')
        self.assertEqual((state['chip'], state['picked'], state['starts']), (NEW, 'OL1502WJ', 18))
        self.assertIsNone(state['remembered'])
        self.assertTrue(page.is_visible('#mtp-stock-chip'))
        self.shot(page, 'labels-OL1502WJ')

        page.check(f'input[name="sessions"][value="{self.keynote.pk}"]')
        page.check(f'input[name="sessions"][value="{self.panel.pk}"]')
        page.select_option('#mtp-stock', 'OL3016LP')
        state = self.settle(page, 'OL3016LP')
        self.assertEqual((state['chip'], state['picked'], state['starts']), (OLD, 'OL3016LP', 12))
        self.assertEqual(state['remembered'], 'OL3016LP')
        self.assertEqual(sorted(state['ticked']), sorted([self.keynote.pk, self.panel.pk]))
        self.assertIn('stock=OL3016LP', state['query'])
        page.wait_for_function("(document.getElementById('mtp-download').getAttribute('href') || '').includes('stock=')")
        state = page.evaluate(STATE)
        self.assertIn('stock=OL3016LP', state['download'])
        self.assertIn('stock=OL3016LP', page.get_attribute('#mtp-frame', 'src'))
        self.shot(page, 'labels-OL3016LP')
        self.assertEqual([], self.errors)

    def test_the_choice_is_remembered_and_a_link_overrides_it(self):
        page = self.open()
        page.select_option('#mtp-stock', 'OL3016LP')
        self.settle(page, 'OL3016LP')
        # A fresh visit with no stock in the address goes to the remembered one,
        # and keeps the A2 tab's ?session= shortcut ticked.
        again = self.open(f'?session={self.panel.pk}')
        state = self.settle(again, 'OL3016LP')
        self.assertEqual((state['chip'], state['starts'], state['ticked']), (OLD, 12, [self.panel.pk]))
        # An address that names a stock wins, and does not change what is remembered.
        linked = self.open('?stock=OL1502WJ')
        state = self.settle(linked, 'OL1502WJ')
        self.assertEqual((state['chip'], state['starts'], state['remembered']), (NEW, 18, 'OL3016LP'))
        self.assertEqual([], self.errors)

    def test_a_remembered_value_that_is_not_an_option_is_ignored(self):
        page = self.open()
        for junk in ('NOPE', '"><img src=x onerror=window.__hit=1>', 'javascript:window.__hit=1'):
            page.evaluate("v => localStorage.setItem('showstack.labelStock', v)", junk)
            page.reload()
            page.wait_for_load_state('networkidle')
            state = self.settle(page, 'OL1502WJ')
            self.assertEqual((state['chip'], state['starts'], state['query']), (NEW, 18, ''))
            self.assertIsNone(page.evaluate('window.__hit || null'))
            self.assertEqual(page.locator('img[src="x"]').count(), 0)
        self.assertEqual([], self.errors)

    def test_calibration_is_kept_per_stock(self):
        page = self.open()
        self.settle(page, 'OL1502WJ')
        page.fill('input[name="dx"]', '1.5')
        page.dispatch_event('input[name="dx"]', 'change')
        page.select_option('#mtp-stock', 'OL3016LP')
        self.settle(page, 'OL3016LP')
        self.assertEqual(page.input_value('input[name="dx"]'), '0')
        page.select_option('#mtp-stock', 'OL1502WJ')
        state = self.settle(page, 'OL1502WJ')
        self.assertEqual(page.input_value('input[name="dx"]'), '1.5')
        self.assertIn('dx=1.5', state['alignment'])
        self.assertEqual([], self.errors)
