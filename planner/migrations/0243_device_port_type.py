"""Issue #240: a port type (Analog / AES / AVB) on I/O device inputs and
outputs. Nullable, no default: every existing port is NULL, "not set". No
data is changed."""
from django.db import migrations, models

PORT_TYPES = [('analog', 'Analog'), ('aes', 'AES'), ('avb', 'AVB')]
HELP = 'Analog, AES or AVB. Not set: offered to every input.'


def _field():
    return models.CharField(blank=True, null=True, max_length=10, choices=PORT_TYPES,
                            verbose_name='Port type', help_text=HELP)


def _valid(name):
    return models.CheckConstraint(
        condition=models.Q(('port_type__isnull', True))
        | models.Q(('port_type__in', ['analog', 'aes', 'avb'])),
        name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('planner', '0242_source_hardware_owner'),
    ]

    operations = [
        migrations.AddField(model_name='deviceinput', name='port_type', field=_field()),
        migrations.AddField(model_name='deviceoutput', name='port_type', field=_field()),
        migrations.AddConstraint(model_name='deviceinput',
                                 constraint=_valid('deviceinput_port_type_valid')),
        migrations.AddConstraint(model_name='deviceoutput',
                                 constraint=_valid('deviceoutput_port_type_valid')),
    ]
