"""Stored links on an I/O port typed otherwise (issue #240), for the pages
that show one port or one input: the device page, the processor page, the
amp rack view and the System Report. The wiring diagram works out the same
thing from its own index (``graph.port_type_mismatch``); both use
``sources.tier``, and a test holds them to the same links.

Read-only, and worked out on every call from the ports' types as they are
now. Nothing is stored and no link is ever changed here.

Checked: a link whose transport is itself a port type (aes / analog / avb)
with an I/O device's input or output at either end -- an amp or processor
input linked to an I/O output, and a 4-wire send / receive. Not checked:
console links (a console channel has no type) and Dante links.
"""
from collections import defaultdict
from dataclasses import dataclass

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q

from planner.connections import sources as S
from planner.models import (PORT_TYPE_NAMES, PORT_TYPE_VALUES, Connection, Device, DeviceInput,
                            DeviceOutput)

PORT_MODELS = {'deviceinput': DeviceInput, 'deviceoutput': DeviceOutput}


@dataclass(frozen=True)
class Mismatch:
    connection: int
    port: tuple             # ('deviceoutput', pk): the I/O port typed otherwise
    device_id: int
    port_type: str          # what the port is
    transport: str          # what the link carries
    source: tuple           # (model name, pk) of the link's from end
    target: tuple           # ... and its to end

    @property
    def port_type_name(self):
        return PORT_TYPE_NAMES[self.port_type]

    @property
    def transport_name(self):
        return PORT_TYPE_NAMES[self.transport]

    @property
    def port_note(self):
        """On the port itself (the device page)."""
        return f'Linked as {self.transport_name}, but this is an {self.port_type_name} port'

    @property
    def input_note(self):
        """On the input the port feeds (the processor page, the rack view)."""
        return f'an {self.port_type_name} output, not {self.transport_name}'


def mismatches(project_id):
    """Every stored link of the project on an I/O port whose type is set and
    is not the link's transport, in Connection order."""
    if project_id is None:
        return []
    cts = {ContentType.objects.get_for_model(model).pk: name
           for name, model in PORT_MODELS.items()}
    rows = list(Connection.objects
                .filter(project_id=project_id, transport__in=PORT_TYPE_VALUES)
                .filter(Q(from_ct_id__in=cts) | Q(to_ct_id__in=cts))
                .order_by('pk')
                .values_list('pk', 'from_ct_id', 'from_id', 'to_ct_id', 'to_id', 'transport'))
    if not rows:
        return []
    wanted = defaultdict(set)
    for _, from_ct, from_id, to_ct, to_id, _ in rows:
        for ct, pk in ((from_ct, from_id), (to_ct, to_id)):
            if ct in cts:
                wanted[cts[ct]].add(pk)
    typed = {}
    for name, pks in wanted.items():
        for pk, port_type, device_id in (PORT_MODELS[name].objects
                                         .filter(pk__in=pks, port_type__isnull=False,
                                                 device__kind=Device.IO)
                                         .values_list('pk', 'port_type', 'device_id')):
            typed[(name, pk)] = (port_type, device_id)
    names = {}
    out = []
    for pk, from_ct, from_id, to_ct, to_id, transport in rows:
        ends = []
        for ct, end_pk in ((from_ct, from_id), (to_ct, to_id)):
            if ct not in names:
                names[ct] = cts.get(ct) or ContentType.objects.get_for_id(ct).model
            ends.append((names[ct], end_pk))
        for end in ends:
            port_type, device_id = typed.get(end, ('', None))
            if S.tier(port_type, transport) == S.MISMATCHED:
                out.append(Mismatch(pk, end, device_id, port_type, transport, *ends))
                break
    return out


def by_port(found):
    """{('deviceoutput', pk): [Mismatch]}."""
    out = defaultdict(list)
    for m in found:
        out[m.port].append(m)
    return dict(out)


def by_target(found):
    """{(to model name, to pk, transport): Mismatch}: one feed per input."""
    return {(m.target[0], m.target[1], m.transport): m for m in found}


def for_connection(connection):
    """The Mismatch of one stored link, or None."""
    if connection is None:
        return None
    return next((m for m in mismatches(connection.project_id)
                 if m.connection == connection.pk), None)
