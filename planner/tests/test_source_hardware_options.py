"""Source Hardware options: a global list plus one list per account.

A SourceHardwareOption with no owner is global: every account's Console page
offers it and only superusers change it. A row with an owner is that
account's own: offered only on the shows that user owns. An owner or editor
of the CURRENT project adds to that project's owner's list (in the admin and
through the Console page's "+ Add new…"), and may rename or delete that
account's rows; nobody else sees them. The console-page add returns a row the
account already sees under another spelling ("RUIO16" for "RUIO-16") instead
of adding one. Inputs store the label as text, so editing a list never
changes an existing show.

Run with::

    python manage.py test planner.tests.test_source_hardware_options \\
        --settings=audiopatch.test_settings
"""

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from planner import source_hardware
from planner.admin import ADDED_SOURCE_HARDWARE_ORDER
from planner.models import Console, ConsoleInput, Project, ProjectMember, SourceHardwareOption
from planner.tests.test_console_patch_picker import staff


class SourceHardwareOptionTests(TestCase):

    def setUp(self):
        self.owner = staff('owner')
        self.project = Project.objects.create(name='Show A', owner=self.owner)
        self.console = Console.objects.create(project=self.project, name='FOH')
        self.input = ConsoleInput.objects.create(console=self.console, input_ch='1', source='Kick',
                                                 source_hardware='Shure AD2')
        self.other = staff('other')
        other = self.other_project = Project.objects.create(name='Show B', owner=self.other)
        self.other_console = Console.objects.create(project=other, name='MON')
        ConsoleInput.objects.create(console=self.other_console, input_ch='1', source='Vox')
        self.editor = staff('editor')
        self.join(self.editor, self.project, 'editor')
        # A viewer here who edits another show: the role HERE decides.
        self.viewer = staff('viewer')
        self.join(self.viewer, self.project, 'viewer')
        self.join(self.viewer, other, 'editor')
        self.root = User.objects.create_superuser('root', 'root@example.com', 'pw')
        # Migration 0174 seeds 'Shure AD2' when the test database is built
        # from migrations; with --settings=audiopatch.test_settings it is not.
        self.option, _ = SourceHardwareOption.objects.get_or_create(
            label='Shure AD2', defaults={'sort_order': 1})

        self.changelist = reverse('admin:planner_sourcehardwareoption_changelist')
        self.add = reverse('admin:planner_sourcehardwareoption_add')
        self.change = reverse('admin:planner_sourcehardwareoption_change', args=[self.option.pk])
        self.delete = reverse('admin:planner_sourcehardwareoption_delete', args=[self.option.pk])
        self.quick_add = reverse('planner:add_source_hardware_option')

    def join(self, user, project, role):
        ProjectMember.objects.create(user=user, project=project, role=role,
                                     invited_by=project.owner)

    def use(self, user, project=None):
        self.client.force_login(user)
        session = self.client.session
        session['current_project_id'] = (project or self.project).pk
        session.save()

    def state(self):
        return list(SourceHardwareOption.objects.order_by('pk').values_list(
            'label', 'sort_order', 'owner_id'))

    def mine(self, label, owner=None):
        return SourceHardwareOption.objects.create(
            label=label, owner=owner or self.owner, sort_order=9999)

    def quick(self, label):
        r = self.client.post(self.quick_add, {'label': label})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def picker(self, console=None):
        """The labels the Console page offers on its first input row."""
        page = self.client.get(reverse('admin:planner_console_change',
                                       args=[(console or self.console).pk]))
        form = page.context['inline_admin_formsets'][0].formset.forms[0]
        return [value for value, _ in form.fields['source_hardware'].choices
                if value not in ('', '__add_new__')]

    # -- owner / editor: add yes, edit no -------------------------------------

    def test_owner_and_editor_can_add_in_the_admin_at_the_end_of_the_list(self):
        for user in (self.owner, self.editor):
            with self.subTest(user=user.username):
                self.use(user)
                page = self.client.get(self.changelist)
                self.assertContains(page, f'href="{self.add}"')
                form = self.client.get(self.add)
                self.assertEqual(form.status_code, 200)
                self.assertNotContains(form, 'name="sort_order"')   # no choosing a position
                label = f'{user.username} rack'
                r = self.client.post(self.add, {'label': label, 'sort_order': 0})
                self.assertEqual(r.status_code, 302)
                added = SourceHardwareOption.objects.get(label=label)
                self.assertEqual(added.sort_order, ADDED_SOURCE_HARDWARE_ORDER)
                self.assertEqual(added.owner, self.owner)    # the show's owner, editor or not

    def test_owner_and_editor_can_add_from_the_console_page(self):
        for user in (self.owner, self.editor):
            with self.subTest(user=user.username):
                self.use(user)
                r = self.client.post(self.quick_add, {'label': f'{user.username} IEM'})
                self.assertEqual(r.status_code, 200, r.content)
                added = SourceHardwareOption.objects.get(label=f'{user.username} IEM')
                self.assertEqual((added.sort_order, added.owner), (9999, self.owner))
                page = self.client.get(reverse('admin:planner_console_change', args=[self.console.pk]))
                self.assertContains(page, 'value="__add_new__"')

    def test_owner_and_editor_cannot_rename_reorder_or_delete_a_global_option(self):
        for user in (self.owner, self.editor):
            with self.subTest(user=user.username):
                self.use(user)
                before = self.state()
                page = self.client.get(self.changelist)
                self.assertEqual(page.status_code, 200)
                self.assertNotContains(page, 'name="form-0-sort_order"')   # no list_editable
                self.assertEqual(self.client.get(self.change).status_code, 200)   # view only
                self.assertEqual(self.client.post(
                    self.change, {'label': 'HACKED', 'sort_order': 5}).status_code, 403)
                self.assertEqual(self.client.post(self.changelist, {
                    'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 1, 'form-0-id': self.option.pk,
                    'form-0-sort_order': 99, '_save': 'Save'}).status_code, 403)
                self.assertEqual(self.client.post(self.delete, {'post': 'yes'}).status_code, 403)
                self.assertEqual(self.state(), before)

    # -- viewer: nothing -------------------------------------------------------

    def test_viewer_cannot_add_even_if_editor_elsewhere(self):
        self.use(self.viewer)
        before = self.state()
        self.assertEqual(self.client.get(self.changelist).status_code, 200)
        self.assertEqual(self.client.get(self.add).status_code, 403)
        self.assertEqual(self.client.post(self.add, {'label': 'Mine'}).status_code, 403)
        self.assertEqual(self.client.post(self.quick_add, {'label': 'Mine'}).status_code, 403)
        self.assertEqual(self.client.post(self.delete, {'post': 'yes'}).status_code, 403)
        self.assertEqual(self.state(), before)
        page = self.client.get(reverse('admin:planner_console_change', args=[self.console.pk]))
        self.assertNotContains(page, 'value="__add_new__"')

    # -- superuser: everything -------------------------------------------------

    def test_superuser_can_add_rename_reorder_and_delete(self):
        self.use(self.root)
        self.client.post(self.add, {'label': 'Sennheiser 6000', 'sort_order': 2})
        added = SourceHardwareOption.objects.get(label='Sennheiser 6000')
        self.assertEqual((added.sort_order, added.owner), (2, None))     # blank owner = global
        self.client.post(self.change, {'label': 'Shure Axient', 'sort_order': 3})
        self.option.refresh_from_db()
        self.assertEqual((self.option.label, self.option.sort_order), ('Shure Axient', 3))
        self.client.post(self.delete, {'post': 'yes'})
        self.assertFalse(SourceHardwareOption.objects.filter(pk=self.option.pk).exists())
        self.assertTrue(SourceHardwareOption.objects.filter(pk=added.pk).exists())

    # -- existing shows --------------------------------------------------------

    def test_editing_the_list_never_changes_an_existing_show(self):
        """Inputs store the label as text: a rename or delete leaves them be,
        and the Console page still shows the old value."""
        self.use(self.root)
        self.client.post(self.change, {'label': 'Shure Axient', 'sort_order': 1})
        self.assertEqual(ConsoleInput.objects.get(pk=self.input.pk).source_hardware, 'Shure AD2')
        self.client.post(reverse('admin:planner_sourcehardwareoption_delete',
                                 args=[self.option.pk]), {'post': 'yes'})
        self.assertEqual(ConsoleInput.objects.get(pk=self.input.pk).source_hardware, 'Shure AD2')
        self.use(self.owner)
        page = self.client.get(reverse('admin:planner_console_change', args=[self.console.pk]))
        self.assertContains(page, '<option value="Shure AD2" selected>Shure AD2</option>')


class AccountListTests(SourceHardwareOptionTests):
    """An account's own options: seen, renamed and deleted by that account
    only."""

    def url(self, name, option):
        return reverse(f'admin:planner_sourcehardwareoption_{name}', args=[option.pk])

    def test_an_added_option_is_offered_on_that_accounts_shows_only(self):
        self.use(self.editor)
        self.quick('Earthworks M23')
        self.assertIn('Earthworks M23', self.picker())
        self.assertContains(self.client.get(self.changelist), 'Earthworks M23')

        self.use(self.other, self.other_project)
        self.assertNotIn('Earthworks M23', self.picker(self.other_console))
        self.assertIn('Shure AD2', self.picker(self.other_console))      # the global one
        self.assertNotContains(self.client.get(self.changelist), 'Earthworks M23')

    def test_another_account_cannot_open_rename_or_delete_it(self):
        option = self.mine('Earthworks M23')
        self.use(self.other, self.other_project)
        before = self.state()
        self.assertNotEqual(self.client.get(self.url('change', option)).status_code, 200)
        self.client.post(self.url('change', option), {'label': 'HACKED'})
        self.client.post(self.url('delete', option), {'post': 'yes'})
        self.assertEqual(self.state(), before)

    def test_the_same_label_can_be_on_two_accounts_lists(self):
        self.use(self.owner)
        self.quick('Earthworks M23')
        self.use(self.other, self.other_project)
        self.assertTrue(self.quick('Earthworks M23')['created'])
        self.assertEqual(SourceHardwareOption.objects.filter(label='Earthworks M23').count(), 2)

    def test_owner_and_editor_can_rename_and_delete_the_accounts_own(self):
        for user in (self.owner, self.editor):
            with self.subTest(user=user.username):
                option = self.mine(f'{user.username} DI')
                self.use(user)
                form = self.client.get(self.url('change', option))
                self.assertContains(form, 'name="label"')
                self.assertNotContains(form, 'name="owner"')
                self.assertNotContains(form, 'name="sort_order"')
                r = self.client.post(self.url('change', option),
                                     {'label': f'{user.username} DI 2', 'owner': '',
                                      'sort_order': 1})
                self.assertEqual(r.status_code, 302)
                option.refresh_from_db()
                self.assertEqual((option.label, option.owner, option.sort_order),
                                 (f'{user.username} DI 2', self.owner, 9999))
                self.assertEqual(self.client.post(
                    self.url('delete', option), {'post': 'yes'}).status_code, 302)
                self.assertFalse(SourceHardwareOption.objects.filter(pk=option.pk).exists())

    def test_a_viewer_sees_the_accounts_own_but_cannot_change_them(self):
        option = self.mine('Earthworks M23')
        self.use(self.viewer)
        before = self.state()
        self.assertContains(self.client.get(self.changelist), 'Earthworks M23')
        self.assertEqual(self.client.post(
            self.url('change', option), {'label': 'HACKED'}).status_code, 403)
        self.assertEqual(self.client.post(
            self.url('delete', option), {'post': 'yes'}).status_code, 403)
        self.assertEqual(self.state(), before)

    def test_the_picker_lists_global_first_then_the_accounts_own_once_each(self):
        SourceHardwareOption.objects.filter(owner=None).exclude(pk=self.option.pk).delete()
        SourceHardwareOption.objects.create(label='XLR Test', sort_order=0)
        self.mine('Zoom H6')
        self.mine('Avalon U5')
        self.mine('Shure AD2')                      # also global: listed once
        self.mine('Hidden', owner=self.other)
        self.use(self.owner)
        self.assertEqual(self.picker(), ['XLR Test', 'Shure AD2', 'Avalon U5', 'Zoom H6'])

    def test_a_superuser_on_the_console_page_adds_to_that_shows_account(self):
        self.use(self.root)
        self.quick('Earthworks M23')
        self.assertEqual(SourceHardwareOption.objects.get(label='Earthworks M23').owner,
                         self.owner)

    def test_a_superuser_moves_an_option_between_an_account_and_the_global_list(self):
        option = self.mine('Earthworks M23')
        self.use(self.root)
        form = self.client.get(self.url('change', option))
        self.assertContains(form, 'name="owner"')
        self.client.post(self.url('change', option),
                         {'label': 'Earthworks M23', 'sort_order': 50, 'owner': ''})
        option.refresh_from_db()
        self.assertIsNone(option.owner)
        self.use(self.other, self.other_project)
        self.assertIn('Earthworks M23', self.picker(self.other_console))

        self.use(self.root)
        self.client.post(self.url('change', option),
                         {'label': 'Earthworks M23', 'sort_order': 50, 'owner': self.owner.pk})
        self.use(self.other, self.other_project)
        self.assertNotIn('Earthworks M23', self.picker(self.other_console))

    def test_a_superuser_sees_every_accounts_options(self):
        self.mine('Earthworks M23')
        self.mine('Heil Test', owner=self.other)
        self.use(self.root)
        page = self.client.get(self.changelist)
        self.assertContains(page, 'Earthworks M23')
        self.assertContains(page, 'Heil Test')

    def test_the_database_refuses_a_duplicate_within_one_list(self):
        self.mine('Earthworks M23')
        for owner in (self.owner, None):
            with self.subTest(owner=owner), self.assertRaises(IntegrityError), \
                    transaction.atomic():
                SourceHardwareOption.objects.create(
                    label='Earthworks M23' if owner else 'Shure AD2', owner=owner)


class SameSpellingTests(SourceHardwareOptionTests):
    """The console-page add returns an option the account already sees under
    another spelling: case, spaces, hyphens and punctuation are ignored."""

    def setUp(self):
        super().setUp()
        self.ruio, _ = SourceHardwareOption.objects.get_or_create(
            label='RUIO-16', defaults={'sort_order': 2})
        self.use(self.owner)

    def test_normalise(self):
        for label in ('RUIO-16', 'RUIO16', 'ruio 16', ' Ruio_16. ', 'R.U.I.O. (16)'):
            self.assertEqual(source_hardware.normalise(label), 'ruio16', label)
        self.assertNotEqual(source_hardware.normalise('RUIO-16'),
                            source_hardware.normalise('RUIO-161'))

    def test_another_spelling_of_a_global_option_returns_it(self):
        before = self.state()
        for label in ('RUIO16', 'ruio 16', 'Ruio_16.', 'RUIO-16'):
            with self.subTest(label=label):
                answer = self.quick(label)
                self.assertEqual((answer['id'], answer['label'], answer['created']),
                                 (self.ruio.pk, 'RUIO-16', False))
        self.assertEqual(self.state(), before)

    def test_another_spelling_of_the_accounts_own_option_returns_it(self):
        first = self.quick('Earthworks M-23')
        self.assertTrue(first['created'])
        before = self.state()
        self.use(self.editor)
        answer = self.quick('earthworks m23')
        self.assertEqual((answer['id'], answer['label'], answer['created']),
                         (first['id'], 'Earthworks M-23', False))
        self.assertEqual(self.state(), before)

    def test_a_global_option_wins_over_the_accounts_own(self):
        self.mine('RUIO16')          # e.g. assigned to the account by a superuser
        self.assertEqual(self.quick('ruio 16')['id'], self.ruio.pk)

    def test_another_accounts_option_is_never_matched_or_revealed(self):
        theirs = self.mine('Earthworks M-23', owner=self.other)
        answer = self.quick('Earthworks M23')
        self.assertTrue(answer['created'])
        self.assertNotEqual(answer['id'], theirs.pk)
        self.assertEqual(answer['label'], 'Earthworks M23')
        self.assertEqual(SourceHardwareOption.objects.get(pk=answer['id']).owner, self.owner)

    def test_a_different_name_is_still_added(self):
        answer = self.quick('RUIO-16 B')
        self.assertTrue(answer['created'])
        self.assertEqual(answer['label'], 'RUIO-16 B')

    def test_a_label_of_punctuation_only_matches_only_itself(self):
        self.assertTrue(self.quick('+')['created'])
        self.assertTrue(self.quick('-')['created'])
        self.assertFalse(self.quick('+')['created'])

    def test_the_admin_add_and_rename_refuse_another_spelling(self):
        before = self.state()
        r = self.client.post(self.add, {'label': 'ruio 16'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Already in the list as &quot;RUIO-16&quot;.')
        self.assertEqual(self.state(), before)

        option = self.mine('Earthworks M23')
        change = reverse('admin:planner_sourcehardwareoption_change', args=[option.pk])
        self.assertContains(self.client.post(change, {'label': 'RUIO16'}), 'Already in the list')
        # Respelling the row itself is not a clash with itself.
        self.assertEqual(self.client.post(change, {'label': 'Earthworks M-23'}).status_code, 302)
