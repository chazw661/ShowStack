from django.db import models
from django.db.models import CheckConstraint, UniqueConstraint, Q
from django.core.validators import MinValueValidator
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.conf import settings
from decimal import ROUND_HALF_UP, Decimal
import math
import os
from django import forms
from django.db import models, transaction



from django.contrib.auth.models import User
from django.db import models
from colorfield.fields import ColorField
import uuid


# ==================== PROJECT SYSTEM MODELS ====================

class Project(models.Model):
    """Container for all show data - allows multi-tenancy"""
    name = models.CharField(max_length=200, help_text="Show/Event name")
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='owned_projects')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Show details
    start_date = models.DateField(blank=True, null=True, verbose_name="Start Date")
    end_date = models.DateField(blank=True, null=True, verbose_name="End Date")
    venue = models.CharField(max_length=200, blank=True)
    client = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    
    # Status
    is_archived = models.BooleanField(default=False)
    invite_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    agent_api_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False,
                                     help_text="API key for the local network monitor agent")
    listen_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False,
                                    help_text="Pairing token for the A2 Listen companion app (Issue #74)")
    # Last heartbeat from the Listen app (source, listeners, phone address…).
    # Lets the Mic Tracker show app status in any browser without the page
    # having to reach the rack Mac directly (Safari blocks https -> http://localhost).
    listen_status = models.JSONField(null=True, blank=True, editable=False)
    listen_status_at = models.DateTimeField(null=True, blank=True, editable=False)

    # Client branding for the beltpack labels (planner.utils.labels.brand).
    # Nothing set prints the default charcoal theme. The logos are
    # ProjectLogo rows, not columns here: this row is loaded on every request.
    brand_bg_color = models.CharField(
        max_length=7, blank=True, default='',
        help_text="Label background, #RRGGBB. Blank: the default charcoal.")
    brand_accent_colors = models.JSONField(
        default=list, blank=True, help_text="0-3 accent colours, #RRGGBB.")
    brand_accent_style = models.CharField(
        max_length=16, default='none',
        choices=[('none', 'None'), ('corner_bars', 'Angled corner bars'),
                 ('edge_stripe', 'Edge stripe')])

    class Meta:
        ordering = ['-updated_at']
        
    def __str__(self):
        return self.name
    
    def get_member_count(self):
        return self.projectmember_set.count() + 1  # +1 for owner
    
    
    def duplicate(self, new_name=None, duplicate_for_user=None):
        """
        Create a complete copy of this project and all related data.
        """
        
        
        from django.db import transaction
        
        # Set defaults
        if new_name is None:
            new_name = f"Copy of {self.name}"
        if duplicate_for_user is None:
            duplicate_for_user = self.owner
        
     
    
        
        # A copy adds outputs one by one: rewrite linked text once, at the end.
        from planner.connections.sources import batched
        with batched(), transaction.atomic():
            # Create new project
            new_project = Project.objects.create(
                name=new_name,
                owner=duplicate_for_user,
                start_date=self.start_date,
                end_date=self.end_date,
                venue=self.venue,
                client=self.client,
                notes=self.notes,
                is_archived=False,  # Always create as active
                brand_bg_color=self.brand_bg_color,
                brand_accent_colors=list(self.brand_accent_colors or []),
                brand_accent_style=self.brand_accent_style,
            )
            for logo in self.logos.all():
                logo.pk = None
                logo.project = new_project
                logo.save()
            
            # Track old_id -> new_object mappings for relationships
            location_map = {}
            amp_location_map = {}
            console_map = {}
            amp_map = {}
            array_map = {}              # PA cable runs link arrays by these
            port_map = {}               # (model, old pk) -> new row: input picker links
            channel_map = {}            # old ConsoleInput pk -> new: I/O port A / B links

            # 1. Duplicate Locations (needed for other models)
            for location in self.location_set.all():
                new_location = Location.objects.create(
                    project=new_project,
                    name=location.name,
                    description=location.description
                )
                location_map[location.id] = new_location

            # 1b. Duplicate AmpLocations (issue #29)
            for amp_location in self.amplocation_set.all():
                new_amp_location = AmpLocation.objects.create(
                    project=new_project,
                    name=amp_location.name,
                    sort_order=amp_location.sort_order,
                    description=amp_location.description,
                )
                amp_location_map[amp_location.id] = new_amp_location
            
            # 2. Duplicate Consoles and their related objects
            for console in self.console_set.all():
                # Get the location if it exists
                new_location = location_map.get(console.location_id) if console.location_id else None
                
                new_console = Console.objects.create(
                    project=new_project,
                    location=new_location,
                    name=console.name,
                    is_template=console.is_template,
                    primary_ip_address=console.primary_ip_address,
                    secondary_ip_address=console.secondary_ip_address
                )
                console_map[console.id] = new_console
                
                # Duplicate Console Inputs. The map lets the I/O device
                # ports below keep their A and B links on the copy.
                for input_obj in console.consoleinput_set.all():
                    channel_map[input_obj.pk] = ConsoleInput.objects.create(
                        console=new_console,
                        dante_number=input_obj.dante_number,
                        input_ch=input_obj.input_ch,
                        source=input_obj.source,
                        source_b=input_obj.source_b,
                        group=input_obj.group,
                        dca=input_obj.dca,
                        mute=input_obj.mute,
                        direct_out=input_obj.direct_out,
                        omni_in=input_obj.omni_in
                    )
                
                # Duplicate Console Aux Outputs
                for aux in console.consoleauxoutput_set.all():
                    port_map[('consoleauxoutput', aux.pk)] = ConsoleAuxOutput.objects.create(
                        console=new_console,
                        dante_number=aux.dante_number,
                        aux_number=aux.aux_number,
                        name=aux.name,
                        mono_stereo=aux.mono_stereo,
                        bus_type=aux.bus_type,
                        omni_in=aux.omni_in,
                        omni_out=aux.omni_out
                    )
                
                # Duplicate Console Matrix Outputs
                for matrix in console.consolematrixoutput_set.all():
                    port_map[('consolematrixoutput', matrix.pk)] = ConsoleMatrixOutput.objects.create(
                        console=new_console,
                        dante_number=matrix.dante_number,
                        matrix_number=matrix.matrix_number,
                        name=matrix.name,
                        mono_stereo=matrix.mono_stereo,
                        destination=matrix.destination,
                        omni_out=matrix.omni_out
                    )
                
                # Duplicate Console Stereo Outputs
                for stereo in console.consolestereooutput_set.all():
                    port_map[('consolestereooutput', stereo.pk)] = ConsoleStereoOutput.objects.create(
                        console=new_console,
                        stereo_type=stereo.stereo_type,
                        name=stereo.name,
                        dante_number=stereo.dante_number,
                        omni_out=stereo.omni_out
                    )
            
            # 3. Duplicate Devices (I/O Devices)
            for device in self.device_set.all():
                new_location = location_map.get(device.location_id) if device.location_id else None
                
                new_device = Device.objects.create(
                project=new_project,
                location=new_location,
                name=device.name,
                input_count=device.input_count,
                output_count=device.output_count,
                primary_ip_address=device.primary_ip_address,
                secondary_ip_address=device.secondary_ip_address,
                console_connection=device.console_connection,
                kind=device.kind,
                dante_network=device.dante_network,
                four_wire_count=device.four_wire_count,
                two_wire_count=device.two_wire_count,
            )
                for comm_port in device.comm_ports.all():
                    port_map[('commport', comm_port.pk)] = CommPort.objects.create(
                        device=new_device, kind=comm_port.kind, number=comm_port.number,
                        destination=comm_port.destination, cable_type=comm_port.cable_type)
                # Duplicate Device Inputs
                for device_input in device.inputs.all():
                   port_map[('deviceinput', device_input.pk)] = DeviceInput.objects.create(
                        device=new_device,
                        input_number=device_input.input_number,
                        signal_name=device_input.signal_name,
                        console_input=channel_map.get(device_input.console_input_id),
                        console_input_b=channel_map.get(device_input.console_input_b_id),
                        port_type=device_input.port_type,
                    )
                
                # Duplicate Device Outputs
                for device_output in device.outputs.all():
                    port_map[('deviceoutput', device_output.pk)] = DeviceOutput.objects.create(
                    device=new_device,
                    output_number=device_output.output_number,
                    signal_name=device_output.signal_name,
                    port_type=device_output.port_type,
                )
            
            # 4. Duplicate Amplifiers
            for amp in self.amp_set.all():
                new_location = amp_location_map.get(amp.location_id) if amp.location_id else None

                # Amp requires a location - skip if we can't map it
                if not new_location:
                    continue
                
                new_amp = Amp.objects.create(
                    project=new_project,
                    location=new_location,
                    amp_model=amp.amp_model,
                    name=amp.name,
                    ip_address=amp.ip_address,
                    leg=amp.leg,
                    in_plan=amp.in_plan,
                    color=amp.color,
                    sort_order=amp.sort_order,
                    nl4_a_pair_1=amp.nl4_a_pair_1,
                    nl4_a_pair_2=amp.nl4_a_pair_2,
                    nl4_b_pair_1=amp.nl4_b_pair_1,
                    nl4_b_pair_2=amp.nl4_b_pair_2,
                    nl8_a_pair_1=amp.nl8_a_pair_1,
                    nl8_a_pair_2=amp.nl8_a_pair_2,
                    nl8_a_pair_3=amp.nl8_a_pair_3,
                    nl8_a_pair_4=amp.nl8_a_pair_4,
                    nl8_b_pair_1=amp.nl8_b_pair_1,
                    nl8_b_pair_2=amp.nl8_b_pair_2,
                    nl8_b_pair_3=amp.nl8_b_pair_3,
                    nl8_b_pair_4=amp.nl8_b_pair_4,
                    cacom_1_ch1=amp.cacom_1_ch1,
                    cacom_1_ch2=amp.cacom_1_ch2,
                    cacom_1_ch3=amp.cacom_1_ch3,
                    cacom_1_ch4=amp.cacom_1_ch4,
                    cacom_2_ch1=amp.cacom_2_ch1,
                    cacom_2_ch2=amp.cacom_2_ch2,
                    cacom_2_ch3=amp.cacom_2_ch3,
                    cacom_2_ch4=amp.cacom_2_ch4,
                    cacom_3_ch1=amp.cacom_3_ch1,
                    cacom_3_ch2=amp.cacom_3_ch2,
                    cacom_3_ch3=amp.cacom_3_ch3,
                    cacom_3_ch4=amp.cacom_3_ch4,
                    cacom_4_ch1=amp.cacom_4_ch1,
                    cacom_4_ch2=amp.cacom_4_ch2,
                    cacom_4_ch3=amp.cacom_4_ch3,
                    cacom_4_ch4=amp.cacom_4_ch4
                )
                # Amp.save() parks a new amp at the bottom of its location
                # group when sort_order is left at 0 (issue #18). That is right
                # for the "Add Amp" button and wrong for a copy, where it
                # renumbers the rack: the amps are iterated in ip_address order
                # (Amp.Meta.ordering), so a duplicated project came out with
                # its racks in a different order than the source. Put the
                # source's value back with an UPDATE rather than another save(),
                # which would re-enter setup_channels().
                if new_amp.sort_order != amp.sort_order:
                    Amp.objects.filter(pk=new_amp.pk).update(
                        sort_order=amp.sort_order)
                    new_amp.sort_order = amp.sort_order

                amp_map[amp.id] = new_amp

                # Amp.save() auto-created a blank channel list sized to the
                # amp model; clear it so the copied channels don't double up
                # (issue #100: a 4-channel amp came out of duplication with 8,
                # numbered 1,1,2,2,3,3,4,4). The source rows win -- they are
                # the ones carrying the patch.
                new_amp.channels.all().delete()

                # Duplicate Amp Channels
                for channel in amp.channels.all():
                    port_map[('ampchannel', channel.pk)] = AmpChannel.objects.create(
                        amp=new_amp,
                        channel_number=channel.channel_number,
                        channel_name=channel.channel_name,
                        channel_setting=channel.channel_setting,
                        avb_stream=channel.avb_stream,
                        aes_input=channel.aes_input,
                        analog_input=channel.analog_input,
                        # The catalogue is shared, so the copy points at
                        # the same section.
                        cabinet_section_id=channel.cabinet_section_id,
                        cabinet_quantity=channel.cabinet_quantity,
                    )
                
               
                
               
               
            
            # 5. Duplicate COMM System
            # Duplicate CommChannels
            for channel in self.comm_channels.all():
                CommChannel.objects.create(
                    project=new_project,
                    channel_number=channel.channel_number,
                    name=channel.name
                )
            
            # Duplicate CommPositions
            for position in self.commposition_set.all():
                CommPosition.objects.create(
                    project=new_project,
                    name=position.name,
                    order=position.order
                )
                            
            # Duplicate CommCrewNames
            for crew in self.commcrewname_set.all():
                CommCrewName.objects.create(
                    project=new_project,
                    name=crew.name
                )
            
            # Duplicate CommBeltPacks and their channels
            # First create a map of old CommChannel IDs to new ones
            comm_channel_map = {}
            for old_channel in self.comm_channels.all():
                new_channel = CommChannel.objects.filter(
                    project=new_project,
                    channel_number=old_channel.channel_number
                ).first()
                if new_channel:
                    comm_channel_map[old_channel.id] = new_channel
            
            for beltpack in self.commbeltpack_set.all():
                # Map unit_location to new location if it exists
                new_unit_location = location_map.get(beltpack.unit_location_id) if beltpack.unit_location_id else None
                
                new_beltpack = CommBeltPack.objects.create(
                    project=new_project,
                    bp_number=beltpack.bp_number,
                    system_type=beltpack.system_type,
                    unit_location=new_unit_location,
                    manufacturer=beltpack.manufacturer,
                    ip_address=beltpack.ip_address,
                    headset=beltpack.headset,
                    audio_pgm=beltpack.audio_pgm,
                    group=beltpack.group
                )
                
                # Duplicate CommBeltPackChannels
                for bp_channel in beltpack.channels.all():
                    CommBeltPackChannel.objects.create(
                        beltpack=new_beltpack,
                        channel_number=bp_channel.channel_number,
                        channel=comm_channel_map.get(bp_channel.channel_id) if bp_channel.channel_id else None
                    )
            
            # 6. Duplicate Mic Tracker System
            # Duplicate Presenters first (needed for sessions).
            # This loop was pasted in twice. The second pass overwrote
            # presenter_map, so every duplicated project started life with two
            # Presenter rows per person and half of them orphaned — a roster
            # that read double before anyone had touched it.
            presenter_map = {}
            for presenter in self.presenters.all():
                new_presenter = Presenter.objects.create(
                    project=new_project,
                    name=presenter.name,
                    notes=presenter.notes,
                    is_mic_label=presenter.is_mic_label,
                )
                presenter_map[presenter.id] = new_presenter

            # Headshots go with them. A copy, not a shared row: the new
            # project is its own tenant, and replacing a photo there must not
            # change the original's.
            for photo in PresenterPhoto.objects.filter(presenter__project=self):
                new_presenter = presenter_map.get(photo.presenter_id)
                if new_presenter is not None:
                    PresenterPhoto.objects.create(
                        presenter=new_presenter, content=photo.content,
                        content_type=photo.content_type, sha256=photo.sha256,
                        width=photo.width, height=photo.height,
                    )

            # Duplicate ShowDays
            showday_map = {}
            for showday in self.showday_set.all():
                new_showday = ShowDay.objects.create(
                    project=new_project,
                    date=showday.date,
                    name=showday.name,
                    is_collapsed=showday.is_collapsed,
                    order=showday.order
                )
                showday_map[showday.id] = new_showday

            # Duplicate MicSessions (through ShowDays)
            session_map = {}
            for old_showday_id, new_showday in showday_map.items():
                old_showday = ShowDay.objects.get(id=old_showday_id)
                for session in old_showday.sessions.all():
                    new_session = MicSession.objects.create(
                        day=new_showday,
                        name=session.name,
                        session_type=session.session_type,
                        start_time=session.start_time,
                        end_time=session.end_time,
                        location=session.location,
                        notes=session.notes,
                        num_mics=session.num_mics,
                        column_position=session.column_position,
                        order=session.order
                    )

                    # MicSession.save() auto-created num_mics blank
                    # assignments; clear them so the copied assignments don't
                    # double up. Same bug as the amp channels above (issue
                    # #100), and the same fix duplicate_session() in views.py
                    # already applies on the single-session path.
                    new_session.mic_assignments.all().delete()

                    session_map[session.id] = new_session

                    # Duplicate MicGroups for this session and build group_map
                    group_map = {}
                    for group in session.mic_groups.all():
                        new_group = MicGroup.objects.create(
                            session=new_session,
                            name=group.name,
                            color=group.color
                        )
                        group_map[group.id] = new_group

                    # Duplicate MicAssignments
                    for assignment in session.mic_assignments.all():
                        new_assignment = MicAssignment.objects.create(
                            session=new_session,
                            rf_number=assignment.rf_number,
                            mic_type=assignment.mic_type,
                            is_micd=assignment.is_micd,
                            is_d_mic=assignment.is_d_mic,
                            active_presenter_index=assignment.active_presenter_index,
                            notes=assignment.notes,
                            # A2 transmitter settings and the issue #74 Listen
                            # channel override. duplicate_to_session() copies
                            # the first three; this loop never did, so a
                            # duplicated show lost every mic's placement,
                            # sensitivity and output level -- the settings an A2
                            # sets on the transmitter before doors.
                            placement=assignment.placement,
                            sensitivity=assignment.sensitivity,
                            output_level=assignment.output_level,
                            input_channel=assignment.input_channel,
                            group=group_map.get(assignment.group_id) if assignment.group_id else None
                        )

                        # Duplicate PresenterSlots for this assignment
                        for slot in assignment.presenter_slots.all():
                            PresenterSlot.objects.create(
                                assignment=new_assignment,
                                presenter=presenter_map.get(slot.presenter_id) if slot.presenter_id else None,
                                order=slot.order,
                                is_active=slot.is_active,
                                mic_type=slot.mic_type,
                                placement=slot.placement,
                                sensitivity=slot.sensitivity,
                                output_level=slot.output_level,
                                notes=slot.notes,
                                photo=None,  # don't copy uploaded files
                                group=group_map.get(slot.group_id) if slot.group_id else None,
                                a2_group=group_map.get(slot.a2_group_id) if slot.a2_group_id else None
                            )

            # Duplicate MicShowInfo (OneToOne)
            if hasattr(self, 'mic_show_info'):
                MicShowInfo.objects.update_or_create(
                    project=new_project,
                    defaults={
                        'show_name': self.mic_show_info.show_name,
                        'venue_name': self.mic_show_info.venue_name,
                        'ballroom_name': self.mic_show_info.ballroom_name,
                        'start_date': self.mic_show_info.start_date,
                        'end_date': self.mic_show_info.end_date,
                        'default_mics_per_session': self.mic_show_info.default_mics_per_session,
                        'default_session_duration': self.mic_show_info.default_session_duration
                    }
                )
            
                # 7. Duplicate Soundvision/PA System
            # First duplicate SoundvisionPredictions
            prediction_map = {}
            for prediction in SoundvisionPrediction.objects.filter(project=self):
                new_showday = showday_map.get(prediction.show_day_id) if prediction.show_day_id else None
                
                new_prediction = SoundvisionPrediction.objects.create(
                    project=new_project,
                    show_day=new_showday,
                    file_name=prediction.file_name,
                    version=prediction.version,
                    date_generated=prediction.date_generated,
                    raw_data=prediction.raw_data,
                    notes=prediction.notes
                )
                prediction_map[prediction.id] = new_prediction
                
                # Duplicate Speaker Arrays for this prediction
                for array in prediction.speaker_arrays.all():
                    new_array = SpeakerArray.objects.create(
                        prediction=new_prediction,
                        source_name=array.source_name,
                        array_base_name=array.array_base_name,
                        symmetry_type=array.symmetry_type,
                        group_context=array.group_context,
                        configuration=array.configuration,
                        bumper_type=array.bumper_type,
                        position_x=array.position_x,
                        position_y=array.position_y,
                        position_z=array.position_z,
                        site_angle=array.site_angle,
                        azimuth=array.azimuth,
                        top_site=array.top_site,
                        bottom_site=array.bottom_site,
                        num_motors=array.num_motors,
                        front_pickup_position=array.front_pickup_position,
                        rear_pickup_position=array.rear_pickup_position,
                        front_motor_load_lb=array.front_motor_load_lb,
                        rear_motor_load_lb=array.rear_motor_load_lb,
                        total_weight_lb=array.total_weight_lb,
                        enclosure_weight_lb=array.enclosure_weight_lb,
                        bottom_elevation=array.bottom_elevation,
                        spatial_dimensions=array.spatial_dimensions,
                        mbar_hole=array.mbar_hole,
                        is_single_point=array.is_single_point,
                        bumper_angle=array.bumper_angle
                    )
                    array_map[array.id] = new_array
                
                    # Duplicate Speaker Cabinets
                    for cabinet in array.cabinets.all():
                        SpeakerCabinet.objects.create(
                            array=new_array,
                            position_number=cabinet.position_number,
                            speaker_model=cabinet.speaker_model,
                            angle_to_next=cabinet.angle_to_next,
                            site_angle=cabinet.site_angle,
                            top_z=cabinet.top_z,
                            bottom_z=cabinet.bottom_z,
                            panflex_setting=cabinet.panflex_setting
                        )
            
           
            
            # 8. Duplicate Power Distribution Plans and their AmplifierAssignments
            for power_plan in self.powerdistributionplan_set.all():
                new_power_plan = PowerDistributionPlan.objects.create(
                    project=new_project,
                    show_day=showday_map.get(power_plan.show_day_id) if power_plan.show_day_id else None,
                    venue_name=power_plan.venue_name,
                    service_type=power_plan.service_type,
                    available_amperage_per_leg=power_plan.available_amperage_per_leg,
                    transient_headroom=power_plan.transient_headroom,
                    safety_margin=power_plan.safety_margin,
                    power_factor=power_plan.power_factor,
                    programme=power_plan.programme,
                    other_electronics_watts=power_plan.other_electronics_watts,
                    generated_at=power_plan.generated_at,
                    notes=power_plan.notes
                )
                
                # Duplicate AmplifierAssignments for this plan
                for assignment in power_plan.amplifier_assignments.all():
                    AmplifierAssignment.objects.create(
                        distribution_plan=new_power_plan,
                        amplifier=assignment.amplifier,  # FK to global AmplifierProfile
                        quantity=assignment.quantity,
                        zone=assignment.zone,
                        position=assignment.position,
                        phase_assignment=assignment.phase_assignment,
                        programme=assignment.programme,
                        load_ohms=assignment.load_ohms,
                        generated=assignment.generated,
                        source_amp=amp_map.get(assignment.source_amp_id),
                        amp_leg=assignment.amp_leg,
                        amp_spare=assignment.amp_spare,
                        notes=assignment.notes
                    )
                if power_plan.is_generated:
                    # The copy's amps are new rows, so its fingerprint is
                    # worked out again: up to date in the copy exactly when
                    # the plan was up to date here.
                    from planner.utils.power_plan_generator import fingerprint, is_stale
                    new_power_plan.source_fingerprint = (
                        'changed' if is_stale(power_plan) else fingerprint(new_project))
                    new_power_plan.save(update_fields=['source_fingerprint'])
            
            # 9. Duplicate System Processors (P1 and Galaxy)
            processor_map = {}
            for sys_proc in self.systemprocessor_set.all():
                new_location = location_map.get(sys_proc.location_id) if sys_proc.location_id else None
                
                # SystemProcessor requires a location - skip if we can't map it
                if not new_location:
                    continue
                
                new_sys_proc = SystemProcessor.objects.create(
                    project=new_project,
                    name=sys_proc.name,
                    device_type=sys_proc.device_type,
                    location=new_location,
                    ip_address=sys_proc.ip_address,
                    notes=sys_proc.notes
                )
                processor_map[sys_proc.id] = new_sys_proc
                
                # Duplicate P1Processor if exists
                if hasattr(sys_proc, 'p1_config'):
                    p1_config = sys_proc.p1_config
                    # Create P1Processor (this will auto-create default channels)
                    new_p1 = P1Processor(
                        system_processor=new_sys_proc,
                        notes=p1_config.notes
                    )
                    new_p1.save()
                    
                    # Delete auto-created default channels
                    new_p1.inputs.all().delete()
                    new_p1.outputs.all().delete()
                    
                    # Now duplicate P1Inputs from original
                    for p1_input in p1_config.inputs.all():
                        port_map[('p1input', p1_input.pk)] = P1Input.objects.create(
                            p1_processor=new_p1,
                            input_type=p1_input.input_type,
                            channel_number=p1_input.channel_number,
                            label=p1_input.label,
                        )
                    
                    # Duplicate P1Outputs
                    for p1_output in p1_config.outputs.all():
                        port_map[('p1output', p1_output.pk)] = P1Output.objects.create(
                            p1_processor=new_p1,
                            output_type=p1_output.output_type,
                            channel_number=p1_output.channel_number,
                            label=p1_output.label,
                            assigned_bus=p1_output.assigned_bus
                        )
                
                # Duplicate GalaxyProcessor if exists
                if hasattr(sys_proc, 'galaxy_config'):
                    galaxy_config = sys_proc.galaxy_config
                    new_galaxy = GalaxyProcessor.objects.create(
                        system_processor=new_sys_proc,
                        notes=galaxy_config.notes
                    )
                    
                    # Duplicate GalaxyInputs
                    for galaxy_input in galaxy_config.inputs.all():
                        port_map[('galaxyinput', galaxy_input.pk)] = GalaxyInput.objects.create(
                            galaxy_processor=new_galaxy,
                            input_type=galaxy_input.input_type,
                            channel_number=galaxy_input.channel_number,
                            label=galaxy_input.label,
                        )
                    
                    # Duplicate GalaxyOutputs
                    for galaxy_output in galaxy_config.outputs.all():
                        port_map[('galaxyoutput', galaxy_output.pk)] = GalaxyOutput.objects.create(
                            galaxy_processor=new_galaxy,
                            output_type=galaxy_output.output_type,
                            channel_number=galaxy_output.channel_number,
                            label=galaxy_output.label,
                            assigned_bus=galaxy_output.assigned_bus,
                            destination=galaxy_output.destination
                        )
            
            # 10. Duplicate PA Zones
            # Note: PAZone has unique=True on name, so we need to generate unique names
            pa_zone_map = {}
            for pa_zone in PAZone.objects.filter(project=self):
                
                
                # Generate unique name for the new zone
                base_name = pa_zone.name
                new_name = base_name
                counter = 1
                while PAZone.objects.filter(name=new_name).exists():
                    new_name = f"{base_name}_{counter}"
                    counter += 1
                
                new_pa_zone = PAZone.objects.create(
                    project=new_project,
                    name=new_name,
                    sort_order=pa_zone.sort_order,
                    zone_type=pa_zone.zone_type
                )
                pa_zone_map[pa_zone.id] = new_pa_zone
            
            # 11. Duplicate PA Cable Schedules and Fan Outs
            for cable in PACableSchedule.objects.filter(project=self):
                new_cable = PACableSchedule.objects.create(
                    project=new_project,
                    label=pa_zone_map.get(cable.label_id) if cable.label_id else None,
                    amp=amp_map.get(cable.amp_id),
                    amp_location=amp_location_map.get(cable.amp_location_id),
                    destination=cable.destination,
                    count=cable.count,
                    cable=cable.cable,
                    notes=cable.notes,
                    drawing_ref=cable.drawing_ref,
                    length=cable.length
                )
                new_cable.speaker_arrays.set(
                    [array_map[a] for a in cable.speaker_arrays.values_list('id', flat=True)
                     if a in array_map])

                # Duplicate PAFanOuts, each with its extensions. Only the
                # fan-outs used to be copied: their extensions and the run's
                # couplers stayed behind, so the copied show ordered less
                # cable and fewer couplers than the show it was copied from.
                for fan_out in cable.fan_outs.all():
                    new_fan_out = PAFanOut.objects.create(
                        cable_schedule=new_cable,
                        fan_out_type=fan_out.fan_out_type,
                        quantity=fan_out.quantity
                    )
                    for ext in fan_out.extensions.all():
                        PAFanOutExtension.objects.create(
                            cable_schedule=new_cable, fan_out=new_fan_out,
                            extension_cable=ext.extension_cable,
                            extension_length=ext.extension_length,
                            quantity=ext.quantity)

                # ... its couplers ...
                for coupler in cable.couplers.all():
                    PACoupler.objects.create(
                        cable_schedule=new_cable,
                        coupler_type=coupler.coupler_type,
                        quantity=coupler.quantity)

                # ... and its daisy-chain links, in order.
                for link in cable.links.all():
                    PACableLink.objects.create(
                        cable_schedule=new_cable, order=link.order,
                        quantity=link.quantity, cable=link.cable,
                        length=link.length, note=link.note)
            
            # 12. Duplicate Audio Checklists and Tasks
            for checklist in self.audio_checklists.all():
                new_checklist = AudioChecklist.objects.create(
                    project=new_project,
                    name=checklist.name
                )
                
                # Duplicate AudioChecklistTasks
                for task in checklist.tasks.all():
                    AudioChecklistTask.objects.create(
                        checklist=new_checklist,
                        task=task.task,
                        task_type=task.task_type,
                        stage=task.stage,
                        sort_order=task.sort_order,
                        day1_status=task.day1_status,
                        day2_status=task.day2_status,
                        day3_status=task.day3_status,
                        day4_status=task.day4_status
                    )
            
            # Input picker links, onto the copy's own outputs and inputs.
            for conn in Connection.objects.filter(project=self).select_related('from_ct', 'to_ct'):
                source = port_map.get((conn.from_ct.model, conn.from_id))
                channel = port_map.get((conn.to_ct.model, conn.to_id))
                if source is not None and channel is not None:
                    Connection.objects.create(
                        project=new_project, from_ct=conn.from_ct, from_id=source.pk,
                        to_ct=conn.to_ct, to_id=channel.pk, transport=conn.transport,
                        cable_type=conn.cable_type, length_ft=conn.length_ft, notes=conn.notes)

            # NOTE: We intentionally do NOT duplicate:
            # - ProjectMember (team members)
            # - Invitations
            # - created_at/updated_at timestamps (automatically set to now)
            
            return new_project



class UserProfile(models.Model):
    """Extended user profile for subscription management"""
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    
    ACCOUNT_TYPES = [
        ('super_user', 'Super User'),
        ('beta', 'Beta Tester'),
        ('paid', 'Paid Subscriber'),
        ('free', 'Free Account'),
    ]
    
    account_type = models.CharField(max_length=20, choices=ACCOUNT_TYPES, default='free')
    can_create_projects = models.BooleanField(default=False)
    
    # Subscription details
    lifetime_discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, 
                                                     help_text="Discount % for lifetime (e.g., 50.00 for 50%)")
    subscription_start = models.DateField(blank=True, null=True)
    subscription_end = models.DateField(blank=True, null=True)
    
    # Per-user UI choices that follow the user between devices, keyed by
    # page, e.g. {"mic_overview": {"hidden": ["type", "notes"]}}.
    ui_prefs = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "User Profile"
        verbose_name_plural = "User Profiles"
    
    def __str__(self):
        return f"{self.user.username} ({self.get_account_type_display()})"


class ProjectMember(models.Model):
    """Users who have been invited to collaborate on a project"""
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    
    ROLES = [
        ('editor', 'Editor - Can view and edit'),
        ('viewer', 'Viewer - Can only view'),
    ]
    
    role = models.CharField(max_length=20, choices=ROLES, default='editor')
    invited_at = models.DateTimeField(auto_now_add=True)
    invited_by = models.ForeignKey(
    User,
    on_delete=models.CASCADE,
    related_name='invitations_sent'  # ← CHANGED TO UNIQUE NAME
)
    
    class Meta:
        unique_together = ['project', 'user']
        verbose_name = "Project Member"
        verbose_name_plural = "Project Members"
    
    def __str__(self):
        return f"{self.user.username} → {self.project.name} ({self.role})"


class ProjectLogo(models.Model):
    """A client logo for the project's beltpack labels: the full logo for
    dark backgrounds, for light ones, or the mark (icon only).

    Its own table for the reason PresenterPhoto is one: Project is loaded on
    every request, and the image only by the few that print or show it. The
    bytes are a normalised PNG or JPEG (planner.utils.image_upload.
    normalize_logo), never the upload as sent.
    """
    KINDS = [
        ('on_dark', 'Logo for dark backgrounds'),
        ('on_light', 'Logo for light backgrounds'),
        ('mark', 'Logo mark (icon only)'),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='logos')
    kind = models.CharField(max_length=16, choices=KINDS)
    content = models.BinaryField()
    content_type = models.CharField(max_length=32)
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )

    class Meta:
        verbose_name = "Project Logo"
        constraints = [
            UniqueConstraint(fields=['project', 'kind'], name='unique_project_logo_kind'),
        ]

    @classmethod
    def store(cls, project, kind, raw, user=None):
        """Normalise ``raw`` and make it ``project``'s ``kind`` logo.

        Raises planner.utils.image_upload.ImageRejected for anything that is
        not an acceptable logo.
        """
        from planner.utils.image_upload import normalize_logo

        content, content_type, width, height, digest = normalize_logo(raw)
        logo, _ = cls.objects.update_or_create(
            project=project, kind=kind,
            defaults={
                'content': content, 'content_type': content_type,
                'sha256': digest, 'width': width, 'height': height,
                'updated_by': user if (user and user.is_authenticated) else None,
            },
        )
        return logo

    def __str__(self):
        return f"{self.get_kind_display()} for {self.project}"



class ProjectAccessRequest(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('denied', 'Denied'),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='access_requests')
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='access_requests')
    requested_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_access_requests'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    assigned_role = models.CharField(
        max_length=20,
        choices=[('editor', 'Editor'), ('viewer', 'Viewer')],
        null=True, blank=True
    )
    message = models.TextField(blank=True, help_text="Optional message from requester")

    class Meta:
        unique_together = ('project', 'requester')
        ordering = ['-requested_at']

    def __str__(self):
        return f"{self.requester.username} → {self.project.name} ({self.status})"


class Crew(models.Model):
    """Owner-scoped named roster of trusted collaborators (Phase 6 — SPEC-06-R01, R02, D-02)."""
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='owned_crews',
    )
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = (('owner', 'name'),)
        ordering = ['name']
        verbose_name = "Crew"
        verbose_name_plural = "Crews"

    def __str__(self):
        return f"{self.name} (owned by {self.owner.username})"


class CrewMember(models.Model):
    """Single-table polymorphic roster row: existing user XOR pending email (Phase 6 — SPEC-06-R01, R02, R06, D-01, D-15)."""
    crew = models.ForeignKey(Crew, on_delete=models.CASCADE)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='crew_memberships',
    )
    email = models.EmailField(null=True, blank=True)

    ROLES = [
        ('editor', 'Editor'),
        ('viewer', 'Viewer'),
    ]
    default_role = models.CharField(max_length=20, choices=ROLES, default='editor')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            CheckConstraint(
                condition=(
                    Q(user__isnull=False, email__isnull=True) |
                    Q(user__isnull=True, email__isnull=False)
                ),
                name='crewmember_user_xor_email',
            ),
            UniqueConstraint(
                fields=['crew', 'user'],
                condition=Q(user__isnull=False),
                name='uniq_crewmember_crew_user',
            ),
            UniqueConstraint(
                fields=['crew', 'email'],
                condition=Q(email__isnull=False),
                name='uniq_crewmember_crew_email',
            ),
        ]
        ordering = ['added_at']
        verbose_name = "Crew Member"
        verbose_name_plural = "Crew Members"

    def __str__(self):
        label = self.user.username if self.user_id else f"{self.email} (pending)"
        return f"{label} → {self.crew.name}"


class CrewProjectAdd(models.Model):
    """Tracks which projects a crew has been bulk-added to (Phase 6 — D-09, supports SPEC-06-R06 auto-claim).

    Read by the auto-claim helper (planner/crew.py) to materialize ProjectMember rows
    for newly-registered users whose email matched a pending CrewMember.
    """
    crew = models.ForeignKey(Crew, on_delete=models.CASCADE, related_name='project_adds')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='crew_adds')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (('crew', 'project'),)
        ordering = ['-added_at']
        verbose_name = "Crew Project Add"
        verbose_name_plural = "Crew Project Adds"

    def __str__(self):
        return f"{self.crew.name} → {self.project.name}"


#-----Console Model----

# Yamaha CL/QL/Rivage PM color palette — matches YAMAHA_TO_HEX in
# planner/utils/reaper_export.py (Phase 2 CSV import stores color names;
# Phase 1 export resolves them to hex via that table).
YAMAHA_COLOR_CHOICES = [
    ('Off',      'Off'),
    ('Red',      'Red'),
    ('Orange',   'Orange'),
    ('Yellow',   'Yellow'),
    ('Green',    'Green'),
    ('Sky Blue', 'Sky Blue'),
    ('Blue',     'Blue'),
    ('Purple',   'Purple'),
    ('Pink',     'Pink'),
    ('White',    'White'),
]

# Phase 4 D-04: reverse-lookup from hex → Yamaha palette name. Built
# once at module load by mining YAMAHA_TO_HEX. 'Off' and 'White' both
# map to None in YAMAHA_TO_HEX and are excluded — engineers who paint
# those colors via the swatch picker fall through to D-04 step 2
# (source.color) or step 3 (None → omit Farb).
from .utils.reaper_export import YAMAHA_TO_HEX as _YAMAHA_TO_HEX
from .utils.power_estimate import PROGRAMME_CHOICES as POWER_PROGRAMME_CHOICES
_HEX_TO_YAMAHA_NAME = {
    hex_val.lower(): name
    for name, hex_val in _YAMAHA_TO_HEX.items()
    if hex_val is not None  # skip 'Off' (None) and 'White' (None)
}


class Console(models.Model):
    project = models.ForeignKey('Project', on_delete=models.CASCADE, null=True, blank=True)
    location = models.ForeignKey('Location', on_delete=models.SET_NULL, null=True, blank=True, related_name='devices')
    location = models.ForeignKey('Location', on_delete=models.SET_NULL, null=True, blank=True, related_name='consoles') 
    name = models.CharField(max_length=100)
    is_template = models.BooleanField(
        default=False, 
        help_text="Mark this console as a template for creating new consoles"
    )
    
    primary_ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="Primary IP Address", help_text="Primary console IP address (optional)")
    secondary_ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="Secondary IP Address", help_text="Secondary console IP address (optional)")

    def __str__(self):
        template_prefix = "[TEMPLATE] " if self.is_template else ""
        return f"{template_prefix}{self.name}"
    
    class Meta:
        verbose_name = "Console"
        verbose_name_plural = "Consoles"
        ordering = ['-is_template', 'name']  # Templates first, then alphabetical


def _channel_label(obj, console_descriptor, number, name):
    """The text for one console channel or bus: "FOH · Ch 3 · Kick".

    Blank parts are left out, so an unnamed bus reads "Aux 3", never
    "Aux 3 - None". The console's name leads only when the console is already
    loaded on this row (``console_descriptor.is_cached``), so printing a row
    never costs a query. The admin's delete confirmation and change messages
    hand each row its console, so they carry the name; the Console page's
    inline rows do not (and that label is hidden anyway).
    """
    parts = []
    if console_descriptor.is_cached(obj):
        console = obj.console
        if console is not None and console.name:
            parts.append(str(console.name).strip())
    parts.append(number)
    if name and str(name).strip():
        parts.append(str(name).strip())
    return " · ".join(p for p in parts if p)


class ConsoleInput(models.Model):
    console = models.ForeignKey(Console, on_delete=models.CASCADE)
    dante_number = models.CharField(max_length=3, blank=True, null=True)
    input_ch = models.CharField(max_length=10, blank=True, null=True)
    source = models.CharField(max_length=100, blank=True, null=True)
    source_b = models.CharField(
        max_length=100, blank=True, null=True,
        verbose_name="Source (B)",
        help_text="Alternate 'B' input source name for this channel, independent of the A source.",
    )

    SOURCE_HARDWARE_CHOICES = [
        ('', '---------'),
        ('Shure AD1', 'Shure AD1'),
        ('Shure AD2', 'Shure AD2'),
        ('Shure ADX1', 'Shure ADX1'),
        ('Shure ADX2', 'Shure ADX2'),
        ('Shure - Beta 87', 'Shure - Beta 87'),
        ('Senn - MKH416', 'Senn - MKH416'),
        ('Senn - MD431', 'Senn - MD431'),
        ('USB DI', 'USB DI'),
        ('AVIO', 'AVIO'),
        ('Arcadia Dante', 'Arcadia Dante'),
        ('RUIO-16', 'RUIO-16'),
        ('FOH', 'FOH'),
        ('RME', 'RME'),
        ('XLR', 'XLR'),
        ('Shure - B91', 'Shure - B91'),
        ('Shure - B52', 'Shure - B52'),
        ('Shure - B98', 'Shure - B98'),
        ('Shure - Beta 181', 'Shure - Beta 181'),
        ('Shure - SM58', 'Shure - SM58'),
        ('Shure - SM57', 'Shure - SM57'),
        ('Shure - KSM137', 'Shure - KSM137'),
        ('Shure - KSM141', 'Shure - KSM141'),
        ('Shure - KSM32', 'Shure - KSM32'),
        ('Shure - KSM27', 'Shure - KSM27'),
        ('Direct Box', 'Direct Box'),
        ('Senn - e604', 'Senn - e604'),
        ('Senn - e901', 'Senn - e901'),
        ('Senn - e904', 'Senn - e904'),
        ('Senn - e906', 'Senn - e906'),
        ('Senn - e935s', 'Senn - e935s'),
        ('Senn - e945', 'Senn - e945'),
        ('Senn - MD421', 'Senn - MD421'),
    ]
    
    source_hardware = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Source Hardware",
        help_text="Pick from the shared Source Hardware list. Manage entries via the Source Hardware Options admin page.",
    )
    source_hardware_b = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Source Hardware (B)",
        help_text="Alternate 'B' input source for this channel (e.g. a wireless backup). Modern consoles offer an A and B input per channel; A is the primary. Pick from the same shared Source Hardware list.",
    )

    color = models.CharField(max_length=20, choices=YAMAHA_COLOR_CHOICES, default='Blue', blank=True)
    default_record = models.BooleanField(
        default=True,
        verbose_name="Include in multitrack",
        help_text="If checked, this channel appears in the multitrack picker and is pre-armed for recording. Uncheck to hide it from multitrack sessions entirely.",
    )

    group = models.CharField(max_length=100, blank=True, null=True)
    dca = models.CharField(max_length=100, blank=True, null=True)
    mute = models.CharField(max_length=100, blank=True, null=True)
    direct_out = models.CharField(max_length=100, blank=True, null=True)
    omni_in = models.CharField(max_length=100, blank=True, null=True)
    

    def __str__(self):
        # "FOH · Ch 3 · Kick". Never runs a query: see _channel_label.
        if self.input_ch:
            number = f"Ch {self.input_ch}"
        elif self.dante_number:
            number = f"Dante {self.dante_number}"
        else:
            number = f"Input {self.pk or 'New'}"
        return _channel_label(self, ConsoleInput.console, number, self.source)



class SourceHardwareOption(models.Model):
    # No owner = the global list, shown to every account and changed only by
    # superusers. An owner = that account's own option, shown only on the
    # shows that user owns. See planner/source_hardware.py.
    owner = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.CASCADE,
        related_name='source_hardware_options',
        help_text="Leave blank for the global list every account sees.",
    )
    label = models.CharField(max_length=50)
    sort_order = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ['sort_order', 'label']
        verbose_name = "Source Hardware Option"
        verbose_name_plural = "Source Hardware Options"
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'label'], name='source_hw_owner_label_uniq'),
            models.UniqueConstraint(
                fields=['label'], condition=models.Q(owner__isnull=True),
                name='source_hw_global_label_uniq'),
        ]

    def __str__(self):
        return self.label


class ConsoleAuxOutput(models.Model):
    console = models.ForeignKey(Console, on_delete=models.CASCADE)
    dante_number = models.IntegerField(null=True, blank=True)
    aux_number = models.CharField(max_length=10)
    name = models.CharField(max_length=100, blank=True, null=True)
    mono_stereo = models.CharField(
        max_length=10,
        choices=[("Mono", "Mono"), ("Stereo", "Stereo")],
        blank=True,
        null=True
    )
    bus_type = models.CharField(
        max_length=10,
        choices=[("Fixed", "Fixed"), ("Variable", "Variable")],
        blank=True,
        null=True
    )
    omni_in = models.CharField(max_length=100, blank=True)
    omni_out = models.CharField(max_length=100, blank=True)
    color = models.CharField(max_length=20, choices=YAMAHA_COLOR_CHOICES, default='Blue', blank=True)
    default_record = models.BooleanField(
        default=True,
        verbose_name="Include in multitrack",
        help_text="If checked, this channel appears in the multitrack picker and is pre-armed for recording. Uncheck to hide it from multitrack sessions entirely.",
    )

    # Processor inputs linked to this output (wiring diagram, PR 2b-3).
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')

    def __str__(self):
        # "FOH · Aux 3 · Drum Wedge". Never runs a query: see _channel_label.
        return _channel_label(self, ConsoleAuxOutput.console,
                              f"Aux {self.aux_number}".strip(), self.name)


class ConsoleMatrixOutput(models.Model):
    console = models.ForeignKey(Console, on_delete=models.CASCADE)
    dante_number = models.IntegerField(null=True, blank=True)
    matrix_number = models.CharField(max_length=10)
    name = models.CharField(max_length=100, blank=True, null=True)
    mono_stereo = models.CharField(
    max_length=10,
    choices=[("Mono", "Mono"), ("Stereo", "Stereo")],
    blank=True,
    null=True
)
    destination = models.CharField(max_length=100, blank=True, null=True)
    omni_out = models.CharField(max_length=100, blank=True, null=True)
    color = models.CharField(max_length=20, choices=YAMAHA_COLOR_CHOICES, default='Blue', blank=True)
    default_record = models.BooleanField(
        default=True,
        verbose_name="Include in multitrack",
        help_text="If checked, this channel appears in the multitrack picker and is pre-armed for recording. Uncheck to hide it from multitrack sessions entirely.",
    )

    # Processor inputs linked to this output (wiring diagram, PR 2b-3).
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')

    def __str__(self):
        # "FOH · Matrix 2 · Delay". Never runs a query: see _channel_label.
        return _channel_label(self, ConsoleMatrixOutput.console,
                              f"Matrix {self.matrix_number}".strip(), self.name)
    
class ConsoleStereoOutput(models.Model):
    STEREO_CHOICES = [
        ('L', 'Stereo Left'),
        ('R', 'Stereo Right'),
        ('M', 'Mono'),
    ]
    console = models.ForeignKey(Console, on_delete=models.CASCADE)
    stereo_type = models.CharField(max_length=2, choices=STEREO_CHOICES, verbose_name="Buss")
    name = models.CharField(max_length=100, blank=True, null=True)
    dante_number = models.IntegerField(null=True, blank=True)
    omni_out = models.CharField(max_length=100, blank=True, null=True)
    color = models.CharField(max_length=20, choices=YAMAHA_COLOR_CHOICES, default='Blue', blank=True)
    default_record = models.BooleanField(
        default=True,
        verbose_name="Include in multitrack",
        help_text="If checked, this channel appears in the multitrack picker and is pre-armed for recording. Uncheck to hide it from multitrack sessions entirely.",
    )

    # Processor inputs linked to this output (wiring diagram, PR 2b-3).
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')

    def __str__(self):
        # "FOH · Stereo Left · Main". Never runs a query: see _channel_label.
        return _channel_label(self, ConsoleStereoOutput.console,
                              self.get_stereo_type_display() or "Stereo", self.name)

    class Meta:
        ordering = ['stereo_type']


def _import_upload_to(instance, filename):
    """Per-console, timestamped path. os.path.basename strips any client-supplied path components (path-traversal mitigation)."""
    from django.utils import timezone
    safe_name = os.path.basename(filename)
    return f'console_imports/{instance.console.project_id}/{instance.console_id}/{timezone.now():%Y%m%dT%H%M%S}-{safe_name}'


class ConsoleImport(models.Model):
    """Immutable audit-history snapshot of one Yamaha Editor CSV/zip upload applied to a Console.

    The CSV file is the truth of what was on the physical console at upload time;
    the ShowStack Console can drift from any single import (engineer edits in admin).
    The ConsoleImport row stays as audit history and re-apply source.
    """
    console = models.ForeignKey(
        'Console', on_delete=models.CASCADE, related_name='imports',
    )
    uploaded_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='console_imports',
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    original_filename = models.CharField(max_length=255)
    raw_file = models.FileField(upload_to=_import_upload_to, blank=True, null=True)
    parsed_sections = models.JSONField(default=dict, blank=True)
    summary = models.JSONField(default=dict, blank=True)
    committed = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Console Import"
        verbose_name_plural = "Console Imports"
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.console.name} — {self.original_filename} ({self.uploaded_at:%Y-%m-%d %H:%M})"


# ──────────────────────────────────────────────────────────────────
# Show templates (per-module templates, PR 1: console)
#
# A template belongs to a USER, not a project. The old library was a
# Console with is_template=True sitting inside some project, which meant a
# template was really a live console that happened to be ticked -- deleting
# the project deleted the template, and importing it copied only the fields
# the import loop remembered to name. ShowTemplate lives outside every
# project; source_project is provenance only and goes NULL if that project
# is deleted.
#
# The Template* child models mirror the Console* models field for field.
# planner/show_templates.py copies them by introspecting the source model,
# and planner/tests/test_show_templates.py fails if a Console* field has no
# mirror here, so a field added to ConsoleInput cannot silently fall out of
# templates the way source_b, color and the stereo outputs fell out of the
# old import. `extra` holds anything a later payload_version needs without
# a schema change.
# ──────────────────────────────────────────────────────────────────

class ShowTemplate(models.Model):
    KIND_CONSOLE = 'console'
    KIND_CHOICES = [
        ('console', 'Console'),
        ('io', 'I/O Device'),
        ('console_io', 'Console + I/O'),
        ('comm', 'COMM Config'),
        ('checklist', 'Checklist'),
    ]

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='show_templates')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    name = models.CharField(max_length=200)
    payload_version = models.PositiveSmallIntegerField(default=1)
    source_project = models.ForeignKey(
        'Project', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
        help_text="The project this template was saved from. Provenance only.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "My template"
        verbose_name_plural = "My templates"
        ordering = ['kind', 'name']
        constraints = [
            UniqueConstraint(
                fields=['owner', 'kind', 'name'],
                name='unique_show_template_name_per_owner_kind',
            ),
        ]

    def __str__(self):
        return self.name


class TemplateConsole(models.Model):
    template = models.ForeignKey(ShowTemplate, on_delete=models.CASCADE, related_name='consoles')
    name = models.CharField(max_length=100)
    # By name, not FK: a Location belongs to a project and the template does
    # not. Loading resolves it with get-or-create in the target project.
    location_name = models.CharField(max_length=100, blank=True)
    primary_ip_address = models.GenericIPAddressField(blank=True, null=True)
    secondary_ip_address = models.GenericIPAddressField(blank=True, null=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.name


class TemplateConsoleInput(models.Model):
    console = models.ForeignKey(TemplateConsole, on_delete=models.CASCADE, related_name='inputs')
    dante_number = models.CharField(max_length=3, blank=True, null=True)
    input_ch = models.CharField(max_length=10, blank=True, null=True)
    source = models.CharField(max_length=100, blank=True, null=True)
    source_b = models.CharField(max_length=100, blank=True, null=True)
    source_hardware = models.CharField(max_length=50, blank=True, null=True)
    source_hardware_b = models.CharField(max_length=50, blank=True, null=True)
    color = models.CharField(max_length=20, default='Blue', blank=True)
    default_record = models.BooleanField(default=True)
    group = models.CharField(max_length=100, blank=True, null=True)
    dca = models.CharField(max_length=100, blank=True, null=True)
    mute = models.CharField(max_length=100, blank=True, null=True)
    direct_out = models.CharField(max_length=100, blank=True, null=True)
    omni_in = models.CharField(max_length=100, blank=True, null=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']


class TemplateConsoleAux(models.Model):
    console = models.ForeignKey(TemplateConsole, on_delete=models.CASCADE, related_name='auxes')
    dante_number = models.IntegerField(null=True, blank=True)
    aux_number = models.CharField(max_length=10)
    name = models.CharField(max_length=100, blank=True, null=True)
    mono_stereo = models.CharField(max_length=10, blank=True, null=True)
    bus_type = models.CharField(max_length=10, blank=True, null=True)
    omni_in = models.CharField(max_length=100, blank=True)
    omni_out = models.CharField(max_length=100, blank=True)
    color = models.CharField(max_length=20, default='Blue', blank=True)
    default_record = models.BooleanField(default=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']


class TemplateConsoleMatrix(models.Model):
    console = models.ForeignKey(TemplateConsole, on_delete=models.CASCADE, related_name='matrices')
    dante_number = models.IntegerField(null=True, blank=True)
    matrix_number = models.CharField(max_length=10)
    name = models.CharField(max_length=100, blank=True, null=True)
    mono_stereo = models.CharField(max_length=10, blank=True, null=True)
    destination = models.CharField(max_length=100, blank=True, null=True)
    omni_out = models.CharField(max_length=100, blank=True, null=True)
    color = models.CharField(max_length=20, default='Blue', blank=True)
    default_record = models.BooleanField(default=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']


class TemplateConsoleStereo(models.Model):
    console = models.ForeignKey(TemplateConsole, on_delete=models.CASCADE, related_name='stereos')
    stereo_type = models.CharField(max_length=2)
    name = models.CharField(max_length=100, blank=True, null=True)
    dante_number = models.IntegerField(null=True, blank=True)
    omni_out = models.CharField(max_length=100, blank=True, null=True)
    color = models.CharField(max_length=20, default='Blue', blank=True)
    default_record = models.BooleanField(default=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']


# ──────────────────────────────────────────────────────────────────
# Multitrack Session Builder (Phase 1 of v2.0)
# Discriminator pattern per CONTEXT.md D-01: no FK to channel models;
# (source_type, source_id) is the discriminator. post_delete signals
# in planner/signals.py convert orphans to source_type='manual'.
# ──────────────────────────────────────────────────────────────────

class MultitrackSession(models.Model):
    """A multitrack recording session built from a console's channels.

    Discriminator-based track sourcing (no FK constraint to channel models)
    keeps beta-tester data safe — D-01 / D-02. Spec correction D-13: console
    is a FK to planner.Console (not Device).
    """
    TARGET_DAW_CHOICES = [
        ('reaper', 'Reaper'),
        ('nuendo_live', 'Nuendo Live'),  # both options available; new sessions default to 'reaper'
    ]
    FEED_SOURCE_CHOICES = [
        ('console_dante', 'Console Dante card'),
        ('rio_direct', 'RIO direct'),
        ('custom', 'Custom'),
    ]
    TRACK_ORDER_MODE_CHOICES = [
        ('console', 'Console channel order'),
        ('dante', 'Dante stream order'),
        ('custom', 'Custom (drag order)'),
    ]

    project = models.ForeignKey(
        'Project', on_delete=models.CASCADE, related_name='multitrack_sessions'
    )
    console = models.ForeignKey(
        'Console', on_delete=models.CASCADE, related_name='multitrack_sessions'
    )
    name = models.CharField(max_length=100)
    target_daw = models.CharField(
        max_length=20, choices=TARGET_DAW_CHOICES, default='reaper'
    )
    feed_source = models.CharField(
        max_length=20, choices=FEED_SOURCE_CHOICES, default='console_dante'
    )
    track_order_mode = models.CharField(
        max_length=10, choices=TRACK_ORDER_MODE_CHOICES, default='console'
    )
    recorder_capacity = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Multitrack Session"
        verbose_name_plural = "Multitrack Sessions"
        ordering = ['-updated_at', 'name']
        unique_together = [('project', 'name')]


# Module-level discriminator → model class dispatch (D-01 / D-14).
def _source_model_for(source_type):
    """Map MultitrackTrack.source_type to the corresponding channel model class."""
    if source_type == 'input':
        return ConsoleInput
    if source_type == 'aux':
        return ConsoleAuxOutput
    if source_type == 'matrix':
        return ConsoleMatrixOutput
    if source_type == 'stereo':
        return ConsoleStereoOutput
    return None  # 'manual' or unknown


class MultitrackTrack(models.Model):
    """One row of a session's track list. Source channel referenced by
    (source_type, source_id) discriminator (D-01) — no FK constraint."""
    SOURCE_TYPE_CHOICES = [
        ('input', 'Input'),
        ('aux', 'Aux Output'),
        ('matrix', 'Matrix Output'),
        ('stereo', 'Stereo Output'),
        ('manual', 'Manual'),
    ]

    session = models.ForeignKey(
        MultitrackSession, on_delete=models.CASCADE, related_name='tracks'
    )
    track_number = models.PositiveIntegerField(default=1)
    source_type = models.CharField(max_length=10, choices=SOURCE_TYPE_CHOICES)
    source_id = models.PositiveIntegerField(null=True, blank=True)
    label_override = models.CharField(max_length=100, blank=True, default='')
    color_override = models.CharField(max_length=7, blank=True, default='')
    enabled = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True, default='')

    @property
    def resolved_source(self):
        """D-14: return the live channel-model instance, or None for manual / orphan."""
        model = _source_model_for(self.source_type)
        if model is None or self.source_id is None:
            return None
        return model.objects.filter(pk=self.source_id).first()

    @property
    def resolved_label(self):
        """D-14: label_override → channel name field → channel number → '(untitled)'."""
        if self.label_override:
            return self.label_override
        src = self.resolved_source
        if src is None:
            return '(untitled)'
        if self.source_type == 'input':
            return src.source or src.input_ch or (
                f'Input {src.dante_number}' if src.dante_number else '(untitled)'
            )
        if self.source_type == 'aux':
            return src.name or f'Aux {src.aux_number}'
        if self.source_type == 'matrix':
            return src.name or f'Matrix {src.matrix_number}'
        if self.source_type == 'stereo':
            return src.name or src.get_stereo_type_display()
        return '(untitled)'

    @property
    def resolved_color(self):
        """D-14 / D-06: color_override only in Phase 1 (Phase 5 may extend)."""
        return self.color_override or None

    @property
    def resolved_dante_number(self):
        """D-14: int Dante stream number across all source types, or None.
        ConsoleInput.dante_number is CharField; the other three are IntegerField —
        normalise both via int() with try/except.
        """
        src = self.resolved_source
        if src is None or not getattr(src, 'dante_number', None):
            return None
        try:
            return int(src.dante_number)
        except (ValueError, TypeError):
            return None

    @property
    def resolved_yamaha_name(self):
        """D-04 (amended 2026-05-14): Yamaha palette name for Nuendo Farb
        mapping, or None.

        Resolution:
          1. color_override hex → reverse-lookup against YAMAHA_TO_HEX.
             If override is a non-palette hex (e.g. '#A1B2C3'), return
             None → exporter omits <int name='Farb'/> per D-05.
          2. None.

        The editor's color swatch is the single source of truth for
        "what color exports". The original D-04 step 2 fell back to
        resolved_source.color (Phase 2 channel-level color field), but
        that pulled Rivage-imported channel colors into Nuendo even
        when the editor showed no override — surprising the engineer.
        HUMAN-UAT on 2026-05-14 surfaced this; resolution is now
        symmetric with resolved_color: override-only.

        Returning None signals 'omit Farb' to the Nuendo exporter.
        Phase 1's resolved_color (hex) is intentionally NOT touched
        here — that contract underpins the byte-stable Reaper exporter.
        """
        if self.color_override:
            name = _HEX_TO_YAMAHA_NAME.get(self.color_override.lower())
            if name:
                return name
            return None  # D-05: hex override but not a palette match
        return None

    def __str__(self):
        return f"#{self.track_number} {self.resolved_label}"

    class Meta:
        verbose_name = "Multitrack Track"
        verbose_name_plural = "Multitrack Tracks"
        ordering = ['track_number']
        indexes = [
            models.Index(
                fields=['source_type', 'source_id'],
                name='mts_track_src_idx',
            ),
        ]


class MultitrackTemplate(models.Model):
    """Owner-scoped (NOT project-scoped) reusable session structure (Phase 3, v3.0).

    D-05 divergence: this model has NO `project` FK. Templates belong to the
    creating engineer and are visible across all of that engineer's projects
    via created_by=request.user filters in the views.
    """
    created_by = models.ForeignKey(
        'auth.User', on_delete=models.CASCADE,
        related_name='multitrack_templates',
    )
    name = models.CharField(max_length=200)
    target_daw = models.CharField(
        max_length=20, choices=MultitrackSession.TARGET_DAW_CHOICES,
    )
    feed_source = models.CharField(
        max_length=20, choices=MultitrackSession.FEED_SOURCE_CHOICES,
    )
    track_order_mode = models.CharField(
        max_length=10, choices=MultitrackSession.TRACK_ORDER_MODE_CHOICES,
    )
    recorder_capacity = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Multitrack Template"
        verbose_name_plural = "Multitrack Templates"
        ordering = ['name']
        unique_together = [('created_by', 'name')]
        indexes = [
            models.Index(fields=['created_by'], name='mtt_owner_idx'),
        ]

    def __str__(self):
        return self.name

    def apply_to_session(self, session):
        """Resolve template slots -> MultitrackTracks on a target session (TPL-02).

        D-02 cross-console portable: slots are keyed by (source_type, source_number).
        For each slot:
          - 'manual' slots always materialise (no channel resolution needed)
          - non-manual slots resolve via _source_model_for(source_type).objects
            .filter(console=session.console, <number_field>=slot.source_number)
          - unresolvable slots are skipped and collected for the banner

        Returns (mapped, skipped, skipped_summary) where:
          - mapped: int count of slots that became tracks
          - skipped: int count of slots that could not resolve
          - skipped_summary: human string for the banner, e.g.
            "matrix 9-12 not present on this console" (empty when skipped == 0)
        """
        number_field = {
            'input': 'input_ch',
            'aux': 'aux_number',
            'matrix': 'matrix_number',
            'stereo': 'stereo_type',
        }
        new_tracks = []
        mapped = 0
        skipped = []  # list of (source_type, source_number) tuples
        for slot in self.slots.all().order_by('position'):
            track_number = len(new_tracks) + 1
            if slot.source_type == 'manual':
                new_tracks.append(MultitrackTrack(
                    session=session,
                    track_number=track_number,
                    source_type='manual',
                    source_id=None,
                    label_override=slot.label_override,
                    color_override=slot.color_override,
                ))
                mapped += 1
                continue
            model = _source_model_for(slot.source_type)
            if model is None:
                skipped.append((slot.source_type, slot.source_number))
                continue
            field = number_field.get(slot.source_type)
            if field is None:
                skipped.append((slot.source_type, slot.source_number))
                continue
            channel = model.objects.filter(
                console=session.console,
                **{field: slot.source_number},
            ).first()
            if channel is None:
                skipped.append((slot.source_type, slot.source_number))
                continue
            new_tracks.append(MultitrackTrack(
                session=session,
                track_number=track_number,
                source_type=slot.source_type,
                source_id=channel.id,
                label_override=slot.label_override,
                color_override=slot.color_override,
            ))
            mapped += 1

        if new_tracks:
            MultitrackTrack.objects.bulk_create(new_tracks)
        return mapped, len(skipped), _summarise_skipped_slots(skipped)


class MultitrackTemplateSlot(models.Model):
    """One row in a template's slot list (Phase 3, v3.0).

    Cross-console portable: keyed by (source_type, source_number) per D-02.
    Apply resolves these against the target console's channel-number CharFields:
      input -> ConsoleInput.input_ch
      aux -> ConsoleAuxOutput.aux_number
      matrix -> ConsoleMatrixOutput.matrix_number
      stereo -> ConsoleStereoOutput.stereo_type ('L'/'R'/'M')
      manual -> no channel resolution; new track materialises with label/color only

    NOTE (D-03): no `enabled` field — every slot is an opt-in-by-design row.
    NOTE (Assumption A5): no `notes` field — slot-level notes deemed redundant
    given engineers re-key tracks in a fresh session.
    """
    template = models.ForeignKey(
        MultitrackTemplate, on_delete=models.CASCADE, related_name='slots',
    )
    position = models.PositiveIntegerField(default=1)
    source_type = models.CharField(
        max_length=10, choices=MultitrackTrack.SOURCE_TYPE_CHOICES,
    )
    source_number = models.CharField(max_length=10, blank=True, default='')
    label_override = models.CharField(max_length=100, blank=True, default='')
    color_override = models.CharField(max_length=7, blank=True, default='')

    class Meta:
        verbose_name = "Multitrack Template Slot"
        verbose_name_plural = "Multitrack Template Slots"
        ordering = ['position']
        unique_together = [('template', 'position')]
        indexes = [
            models.Index(fields=['template', 'position'], name='mtt_slot_pos_idx'),
        ]

    def __str__(self):
        return f'#{self.position} {self.source_type} {self.source_number}'


class SignalFlowDiagram(models.Model):
    """Signal Flow Diagrammer canvas (v2.2). Single-blob persistence model.

    canvas_state stores the full JointJS `graph.toJSON()` output as a JSON blob.
    viewport stores pan/zoom state (Phase 8 wires this).
    version is the optimistic-locking token (Phase 9 wires this).

    RETIRED: the editor, its routes and its admin are gone; the rows are kept
    until a later PR drops the model. ``manage.py export_signal_flow_diagrams``
    is the only way to read them now.
    """

    project = models.ForeignKey(
        'Project', on_delete=models.CASCADE, related_name='signal_flow_diagrams'
    )
    name = models.CharField(max_length=200)
    canvas_state = models.JSONField(default=dict, blank=True)
    viewport = models.JSONField(default=dict, blank=True)
    version = models.IntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Signal Flow Diagram"
        verbose_name_plural = "Signal Flow Diagrams"
        ordering = ['-updated_at', 'name']
        unique_together = [('project', 'name')]

    def __str__(self):
        return self.name


def _summarise_skipped_slots(skipped):
    """Build a human-readable summary string from a list of (source_type, source_number) tuples.

    Used by MultitrackTemplate.apply_to_session for D-10's banner text.
    Groups by source_type and lists the missing source_numbers.

    Examples:
      [('matrix', '9'), ('matrix', '10'), ('matrix', '11')]
        -> "matrix 9, 10, 11 not present on this console"
      [('input', '33'), ('aux', '5')]
        -> "input 33; aux 5 not present on this console"
      [] -> ""
    """
    if not skipped:
        return ''
    grouped = {}
    for source_type, source_number in skipped:
        grouped.setdefault(source_type, []).append(source_number)
    parts = []
    for source_type, numbers in grouped.items():
        parts.append(f"{source_type} {', '.join(numbers)}")
    return '; '.join(parts) + ' not present on this console'


    # planner/models.py

from django.db import models

# What an I/O device's jack is (issue #240). The values are
# ``Connection.transport`` values, so a port and the link on it compare
# directly. Dante is how a device reaches the console, never a jack. A port
# with no type set stores NULL -- never '' (``port_type_constraint``).
PORT_ANALOG, PORT_AES, PORT_AVB = ('analog', 'Analog'), ('aes', 'AES'), ('avb', 'AVB')
PORT_TYPES = [PORT_ANALOG, PORT_AES, PORT_AVB]
PORT_TYPE_VALUES = [value for value, _ in PORT_TYPES]
PORT_TYPE_NAMES = dict(PORT_TYPES)


def port_type_field():
    return models.CharField(
        max_length=10, null=True, blank=True, choices=PORT_TYPES, verbose_name='Port type',
        help_text='Analog, AES or AVB. Not set: offered to every input.')


def port_type_constraint(model_name):
    return CheckConstraint(
        condition=Q(port_type__isnull=True) | Q(port_type__in=PORT_TYPE_VALUES),
        name=f'{model_name}_port_type_valid')


class Device(models.Model):
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    location = models.ForeignKey('Location', on_delete=models.SET_NULL, null=True, blank=True, related_name='devices')
    name = models.CharField(max_length=200)
    input_count = models.PositiveIntegerField(default=0)
    output_count = models.PositiveIntegerField(default=0)
    primary_ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="Primary IP Address", help_text="Primary device IP address (optional)")
    secondary_ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="Secondary IP Address", help_text="Secondary device IP address (optional)")
    # How the device reaches the console(s): the wiring diagram's transport
    # for its console links (Dante is a network feed, the rest are cables).
    # One per device; blank = not set.
    CONSOLE_CONNECTION_CHOICES = [
        ('dante', 'Dante'),
        ('twinlane', 'TWINLANe'),
        ('madi', 'MADI'),
        ('analog', 'Analog'),
        ('other', 'Other'),
    ]
    console_connection = models.CharField(
        max_length=10, blank=True, default='', choices=CONSOLE_CONNECTION_CHOICES,
        verbose_name="Console connection",
        help_text="How this device connects to the console")
    # io: a stage box, an interface, a computer -- ports patched to consoles,
    # processors and amps. comm: an intercom main station (Arcadia ...): its
    # ``input_count`` / ``output_count`` are its Dante ins / outs, it has
    # 4-wire and 2-wire ports (``CommPort``), and its patch is edited only on
    # its own page (``planner/connections/comm_patch.py``). Nothing to do
    # with COMM Config or the beltpack models.
    IO, COMM = 'io', 'comm'
    KIND_CHOICES = [(IO, 'I/O device'), (COMM, 'Comm device')]
    kind = models.CharField(max_length=4, choices=KIND_CHOICES, default=IO)
    # Free text ("Main 96k", "Comms 48k"); compared ignoring case and outer
    # spaces (``network_key``). Blank = not set.
    dante_network = models.CharField(
        max_length=40, blank=True, default='', verbose_name="Dante network",
        help_text='Which Dante network this device is on, e.g. "Main 96k" or "Comms 48k"')
    four_wire_count = models.PositiveIntegerField(default=0, verbose_name="4-wire ports")
    two_wire_count = models.PositiveIntegerField(default=0, verbose_name="2-wire ports")

    def __str__(self):
        return self.name

    @property
    def is_comm(self):
        return self.kind == self.COMM

    @staticmethod
    def network_key(value):
        return (value or '').strip().casefold()

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Device"
        verbose_name_plural = "Devices"
        ordering = ['name']  # or ['id']

    

class DeviceInput(models.Model):
    device = models.ForeignKey(Device, related_name="inputs", on_delete=models.CASCADE)
    input_number = models.IntegerField(blank=True, null=True)
    signal_name = models.CharField(max_length=100, blank=True)  # e.g. "Wless 1 Analogue"
    console_input = models.ForeignKey(
        'ConsoleInput', 
        on_delete=models.SET_NULL, 
        blank=True, 
        null=True,
        related_name='device_inputs'
    )
    # The channel this port feeds as its B input. Independent of A: a B link
    # never writes signal_name, and A never writes this. At most one port per
    # channel (enforced by the forms and the Console-page picker, not the DB,
    # so a B moved between two ports in one save is not refused).
    console_input_b = models.ForeignKey(
        'ConsoleInput',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='device_inputs_b',
        verbose_name='Console input (B)',
    )
    port_type = port_type_field()
    # Comms patch links ending at / starting from this port; deleting the
    # port deletes them.
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')

    def save(self, *args, **kwargs):
        # Auto-populate input_number if not set
        if self.input_number is None:
            # Find the highest existing input_number for this device
            existing_inputs = DeviceInput.objects.filter(device=self.device)
            if existing_inputs.exists():
                max_number = existing_inputs.aggregate(models.Max('input_number'))['input_number__max']
                self.input_number = (max_number or 0) + 1
            else:
                self.input_number = 1
        
        super().save(*args, **kwargs)


    def __str__(self):
     return f"Input {self.input_number or 'N/A'}: {self.signal_name or 'No signal'}"
    
    class Meta:
        verbose_name = "I/O Device Input"
        verbose_name_plural = "I/O Device Inputs"
        constraints = [port_type_constraint('deviceinput')]
    
class DeviceOutput(models.Model):
    device = models.ForeignKey(Device, related_name="outputs", on_delete=models.CASCADE)
    output_number = models.IntegerField(blank=True, null=True) 
    signal_name = models.CharField(max_length=100, blank=True, null=True)
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'model__in': ('consoleauxoutput', 'consolematrixoutput',
                                    'consolestereooutput')}
    )
    object_id = models.PositiveIntegerField(null=True, blank=True)
    console_output = GenericForeignKey('content_type', 'object_id')
    port_type = port_type_field()
    # Amp inputs linked to this output; deleting it deletes the links.
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')
    # A comm device's Dante Out feeding this output.
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')




    def save(self, *args, **kwargs):
        # Auto-populate output_number if not set
        if self.output_number is None:
            # Find the highest existing output_number for this device
            existing_outputs = DeviceOutput.objects.filter(device=self.device)
            if existing_outputs.exists():
                max_number = existing_outputs.aggregate(models.Max('output_number'))['output_number__max']
                self.output_number = (max_number or 0) + 1
            else:
                self.output_number = 1
        
        super().save(*args, **kwargs)




    def __str__(self):
        return f"Output {self.output_number or 'N/A'}: {self.signal_name or 'No signal'}"
    
    class Meta:
        verbose_name = "I/O Device Output"
        verbose_name_plural = "I/O Device Outputs"
        constraints = [port_type_constraint('deviceoutput')]


class CommPort(models.Model):
    """A 4-wire or 2-wire port on a comm device.

    A 4-wire port's two directions are ``Connection`` rows (send: this port
    -> an I/O device input; receive: an I/O device output -> this port), both
    analog. A 2-wire port goes wherever its ``destination`` text says: no
    device, no Connection."""
    FOUR_WIRE, TWO_WIRE = '4w', '2w'
    KIND_CHOICES = [(FOUR_WIRE, '4-wire'), (TWO_WIRE, '2-wire')]
    KIND_LABEL = {FOUR_WIRE: '4W', TWO_WIRE: '2W'}
    DEFAULT_4W_CABLE = '4W adapter'

    device = models.ForeignKey(Device, related_name='comm_ports', on_delete=models.CASCADE)
    kind = models.CharField(max_length=2, choices=KIND_CHOICES)
    number = models.PositiveIntegerField()
    destination = models.CharField(max_length=100, blank=True, default='')   # 2-wire only
    cable_type = models.CharField(max_length=40, blank=True, default='')     # 2-wire only
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')

    class Meta:
        ordering = ['device_id', 'kind', 'number']
        constraints = [UniqueConstraint(fields=['device', 'kind', 'number'],
                                        name='comm_port_unique_per_device')]

    @property
    def label(self):
        return f'{self.KIND_LABEL[self.kind]} {self.number}'

    def __str__(self):
        return self.label
    




    #-------Amps--------


# Issue #26: suggested presets for the Amp.preset dropdown. Free-text is
# still allowed — the admin renders an <input list> so users can pick one
# of these or type any custom name.
AMP_PRESET_SUGGESTIONS = (
    'KARA II_110',
    'KARA II_90',
    'KARA II_70',
    'KARA',
    'KIVA',
    'KIVA II',
    'Syva',
    'Syva Low',
    'Syva Sub',
    'X8',
    'X12',
    '5XT',
    'SB18_60',
    'SB18_100',
    'KS28_60',
    'KS28_100',
    'KS_28_100',
    'K2_110',
    'K2_90',
    'K2_70',
    'L2',
    'L2D',
    'CUSTOM',
)


# Updated models based on spreadsheet analysis
# Add these models to your existing models.py file

class Location(models.Model):
    """Physical locations for non-amp equipment (consoles, I/O devices, processors, beltpacks)."""
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    name = models.CharField(max_length=100, help_text="e.g., FOH, Monitor World, Stage")
    sort_order = models.IntegerField(default=0)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Equip Location"
        verbose_name_plural = "Equip Locations"
        ordering = ['sort_order', 'name']


class AmpLocation(models.Model):
    """Physical amp-rack locations. Issue #29: separated from Location so the
    Amp Assignment page doesn't list equipment locations and vice versa."""
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    name = models.CharField(max_length=100, help_text="e.g., HL LA Racks, HR LA Racks, SL Sub Racks")
    sort_order = models.IntegerField(default=0)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Amp Location"
        verbose_name_plural = "Amp Locations"
        ordering = ['sort_order', 'name']



class AmpModel(models.Model):
    """Predefined amplifier models with specifications"""  
    manufacturer = models.CharField(max_length=100)
    model_name = models.CharField(max_length=100)
    channel_count = models.IntegerField()
    
    # Input types available
    has_analog_inputs = models.BooleanField(default=True)
    has_aes_inputs = models.BooleanField(default=False)
    has_avb_inputs = models.BooleanField(default=False)
    
    # NL4 Configuration
    nl4_connector_count = models.IntegerField(
        default=0, 
        choices=[(0, 'None'), (1, '1 NL4'), (2, '2 NL4')]
    )
    

    nl8_connector_count = models.IntegerField(
    default=0,
    choices=[(0, 'None'), (1, '1 NL8'), (2, '2 NL8')]
    )
    
    # Cacom configuration  
    cacom_output_count = models.IntegerField(default=0)

    # SC32 Configuration (for LA7.16 and similar)
    sc32_connector_count = models.IntegerField(
        default=0,
        choices=[(0, 'None'), (1, '1 SC32')]
    )

    # The power figures for this model. The rack view's AmpModel and the power
    # plan's AmplifierProfile are separate catalogues; this is what lets an amp
    # in a rack resolve to its mains-draw table.
    power_profile = models.ForeignKey(
        'AmplifierProfile', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='amp_models',
        help_text="Amplifier Profile holding this model's power figures",
    )

    class Meta:
        verbose_name = "Amp Model Template"
        verbose_name_plural = "Amp Model Templates"  # Child - End of tree
        ordering = ['id']
    
    def __str__(self):
        return f"{self.manufacturer} {self.model_name}"


class Amp(models.Model):
    """Individual amplifier instance"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    location = models.ForeignKey(AmpLocation, on_delete=models.CASCADE, related_name='amps')
    amp_model = models.ForeignKey(AmpModel, on_delete=models.PROTECT, 
        null=True,  
        blank=True )
       
    name = models.CharField(
        max_length=100, 
        help_text="Unique identifier (e.g., 'LA12X-1', 'Stage Left 1')"
    )
    sort_order = models.IntegerField(default=0, help_text="Order within location group")
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    preset = models.CharField(
        max_length=100,
        blank=True,
        default='',
        help_text="Preset name loaded on this amp (e.g., 'KS28 SUB', 'K2 MAIN')"
    )

    # The mains leg this amp is on. Blank = auto: a generated power plan
    # balances it. A leg set here is never moved by the plan.
    LEG_CHOICES = [('', 'Auto'), ('L1', 'L1'), ('L2', 'L2'), ('L3', 'L3')]
    leg = models.CharField(
        max_length=2, blank=True, default='', choices=LEG_CHOICES,
        help_text="Mains leg; blank = balanced by the generated power plan",
    )

    # A spare amp is racked and powered but carries no programme: a generated
    # power plan counts it at its idle draw.
    IN_USE, SPARE = 'in_use', 'spare'
    IN_PLAN_CHOICES = [(IN_USE, 'In use'), (SPARE, 'Spare')]
    in_plan = models.CharField(
        max_length=8, default=IN_USE, choices=IN_PLAN_CHOICES, verbose_name='In plan',
        help_text="Spare: counted at idle on the generated power plan",
    )

    color = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        default='#FFFFFF',
        help_text="Background color for this amp in lists (hex code, e.g., #FF5733)"
    )

    # NL4 Connector A (if present)
    # Issue #31: four generic outputs labeled 1-4 surfaced on the rack-view
    # card (matches the original spreadsheet). Connector-specific fields below
    # (NL4 / NL8 / Cacom / SC32) stay on the model so the Deep-edit form is
    # unchanged, but the rack view only edits these four.
    output_1 = models.CharField(max_length=50, blank=True, default='', verbose_name="Output 1")
    output_2 = models.CharField(max_length=50, blank=True, default='', verbose_name="Output 2")
    output_3 = models.CharField(max_length=50, blank=True, default='', verbose_name="Output 3")
    output_4 = models.CharField(max_length=50, blank=True, default='', verbose_name="Output 4")

    nl4_a_pair_1 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL4-A Pair 1 +/-",
        help_text="e.g., 'Ch1/Ch2' or 'Left/Right'"
    )
    nl4_a_pair_2 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL4-A Pair 2 +/-", 
        help_text="e.g., 'Ch3/Ch4' or 'Sub L/Sub R'"
    )
    
    # NL4 Connector B (if present)
    nl4_b_pair_1 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL4-B Pair 1 +/-",
        help_text="e.g., 'Ch5/Ch6'"
    )
    nl4_b_pair_2 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL4-B Pair 2 +/-",
        help_text="e.g., 'Ch7/Ch8'"
    )

    # NL8 Connector A (if present)
    nl8_a_pair_1 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-A Pair 1 +/-",
        help_text="e.g., 'Ch1/Ch2'"
    )
    nl8_a_pair_2 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-A Pair 2 +/-",
        help_text="e.g., 'Ch3/Ch4'"
    )
    nl8_a_pair_3 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-A Pair 3 +/-",
        help_text="e.g., 'Ch5/Ch6'"
    )
    nl8_a_pair_4 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-A Pair 4 +/-",
        help_text="e.g., 'Ch7/Ch8'"
    )
    
    # NL8 Connector B (if present)
    nl8_b_pair_1 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-B Pair 1 +/-",
        help_text="e.g., 'Ch1/Ch2'"
    )
    nl8_b_pair_2 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-B Pair 2 +/-",
        help_text="e.g., 'Ch3/Ch4'"
    )
    nl8_b_pair_3 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-B Pair 3 +/-",
        help_text="e.g., 'Ch5/Ch6'"
    )
    nl8_b_pair_4 = models.CharField(
        max_length=50, blank=True,
        verbose_name="NL8-B Pair 4 +/-",
        help_text="e.g., 'Ch7/Ch8'"
    )
    
    # Cacom outputs (if present)
  # CaCom outputs - 4 channels per connector
    # CaCom 1 (Channels 1-4)
    cacom_1_ch1 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 1 - Ch1")
    cacom_1_ch2 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 1 - Ch2")
    cacom_1_ch3 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 1 - Ch3")
    cacom_1_ch4 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 1 - Ch4")

    # CaCom 2 (Channels 5-8)
    cacom_2_ch1 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 2 - Ch5")
    cacom_2_ch2 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 2 - Ch6")
    cacom_2_ch3 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 2 - Ch7")
    cacom_2_ch4 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 2 - Ch8")

    # CaCom 3 (Channels 9-12)
    cacom_3_ch1 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 3 - Ch9")
    cacom_3_ch2 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 3 - Ch10")
    cacom_3_ch3 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 3 - Ch11")
    cacom_3_ch4 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 3 - Ch12")

    # CaCom 4 (Channels 13-16)
    cacom_4_ch1 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 4 - Ch13")
    cacom_4_ch2 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 4 - Ch14")
    cacom_4_ch3 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 4 - Ch15")
    cacom_4_ch4 = models.CharField(max_length=100, blank=True, verbose_name="CaCom 4 - Ch16")


    # SC32 output (if present) - 16 channels on single connector
    # SC32 channels 1-4
    sc32_ch1 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch1")
    sc32_ch2 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch2")
    sc32_ch3 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch3")
    sc32_ch4 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch4")
    # SC32 channels 5-8
    sc32_ch5 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch5")
    sc32_ch6 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch6")
    sc32_ch7 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch7")
    sc32_ch8 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch8")
    # SC32 channels 9-12
    sc32_ch9 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch9")
    sc32_ch10 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch10")
    sc32_ch11 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch11")
    sc32_ch12 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch12")
    # SC32 channels 13-16
    sc32_ch13 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch13")
    sc32_ch14 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch14")
    sc32_ch15 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch15")
    sc32_ch16 = models.CharField(max_length=100, blank=True, verbose_name="SC32 - Ch16")
    
    class Meta:
        verbose_name = "Amplifier"
        verbose_name_plural = "Amplifiers"
        ordering = ['ip_address']

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        old_model = None

        if not is_new:
            try:
                old_amp = Amp.objects.get(pk=self.pk)
                old_model = old_amp.amp_model
            except Amp.DoesNotExist:
                pass
        elif self.location_id and not self.sort_order:
            # Issue #18: park new amps at the bottom of their location group
            # so the changelist matches what the engineer expects after
            # clicking "Add Amp". Only triggers when sort_order is the default
            # 0 — explicit callers can still set their own.
            max_order = Amp.objects.filter(
                project=self.project,
                location=self.location,
            ).aggregate(models.Max('sort_order'))['sort_order__max'] or 0
            self.sort_order = max_order + 1

        super().save(*args, **kwargs)

        # Auto-create/update channels when amp is created or model changes.
        #
        # The `old_model and` guard this used to carry meant "the model
        # changed from one model to another", which silently excluded the
        # case that matters most for a nullable FK: going from no model to
        # a model. An amp first saved with the dropdown left empty then
        # kept zero channels forever, however many times you came back and
        # picked one -- the dropdown appeared to do nothing. Comparing the
        # two values plainly covers all of it, and setup_channels() returns
        # early when there is still no model to size the list from:
        #
        #   new amp            -> build (or no-op while model-less)
        #   model A -> model B -> reconcile the count
        #   no model -> model  -> build        <- was missed
        #   model -> no model  -> no-op, channels kept
        #   unchanged          -> not called
        if is_new or old_model != self.amp_model:
            self.setup_channels()
    
    def setup_channels(self):
        """Create or adjust channels based on amp model.

        ``amp_model`` is null=True/blank=True, so the admin renders its
        dropdown as optional and an engineer can save an amp without one
        -- on the Add form, or by clearing it on the change form to pick
        a different one. This method used to dereference it regardless
        and turn either into a 500.

        With no model there is nothing to size the channel list from, so
        leave the existing channels alone rather than treating the target
        as zero and deleting them: the names, AVB streams and AES/analog
        assignments on those rows are the engineer's work, and "clear the
        model" is usually a step towards choosing another one, not an
        instruction to discard a rack's patch. Picking a model runs this
        again and the count is reconciled then.
        """
        if self.amp_model_id is None:
            return

        target_count = self.amp_model.channel_count

        # Work from the numbers that exist, not from how many rows there are.
        # A count-based range (current_count + 1 .. target_count) assumes the
        # existing channels are a gapless 1..current_count run. They need not
        # be: trim to a smaller model, hand-delete a row, or any legacy data
        # leaves holes, and then the range starts past a number that is
        # already taken -- so the "missing" channel it created was a second
        # copy of an existing one. That is now a UniqueConstraint violation
        # rather than a silent duplicate, so compute the gap properly.
        existing = set(
            self.channels.values_list('channel_number', flat=True)
        )

        missing = [n for n in range(1, target_count + 1) if n not in existing]
        for n in missing:
            AmpChannel.objects.create(
                amp=self,
                channel_number=n,
                channel_name=""
            )

        if any(n > target_count for n in existing):
            # Remove channels the new model does not have.
            self.channels.filter(channel_number__gt=target_count).delete()
    
    def __str__(self):
        # Without the guard an amp awaiting a model reads
        # "SL LA12X #1 - None" in every dropdown and log line.
        if self.amp_model_id is None:
            return f"{self.name} (no model)"
        return f"{self.name} - {self.amp_model}"


# The rack card's routing note (rack_view.html's zonesConflict) follows the
# same rule.
def routing_zones_conflict(routed, implied):
    """True for a real routing conflict between the CH block's zone and the
    zone a cabinet section implies: LF vs HF, HF vs SB, LF vs SB and so on.
    Empty on either side is no conflict (no routing set, no cabinet, or a
    section with no zone of its own such as MF). PA is neutral: a PA channel
    can feed anything and a full-range box can sit on any zone, so PA never
    conflicts."""
    if not routed or not implied or 'PA' in (routed, implied):
        return False
    return routed != implied


class AmpChannel(models.Model):
    """Individual channel within an amplifier"""
    amp = models.ForeignKey(Amp, on_delete=models.CASCADE, related_name='channels')
    channel_number = models.IntegerField()
    channel_name = models.CharField(max_length=100, blank=True, default="")
    # The source outputs this channel's inputs are linked to (PR 2b-2).
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')

    # Issue #30: per-channel speaker-zone routing label that lived in the
    # original spreadsheet (PA_A/LF_B/HF_C/SB_D etc.). A 4-channel amp records
    # role + input (A-D). An amp with more channels (LA7.16) records the role
    # only: its input routing is done in LA Network Manager.
    ROUTING_ROLES = ('PA', 'LF', 'HF', 'SB')
    ROLE_AND_INPUT_CHOICES = [('', '---------')] + [
        (f'{zone}_{slot}', f'{zone}_{slot}')
        for zone in ROUTING_ROLES
        for slot in ('A', 'B', 'C', 'D')
    ]
    ROLE_ONLY_CHOICES = [('', '---------')] + [(zone, zone) for zone in ROUTING_ROLES]
    CHANNEL_SETTING_CHOICES = ROLE_AND_INPUT_CHOICES + ROLE_ONLY_CHOICES[1:]
    ROLE_AND_INPUT_MAX_CHANNELS = 4
    channel_setting = models.CharField(
        max_length=20, blank=True, default='',
        choices=CHANNEL_SETTING_CHOICES,
        verbose_name="Channel Setting",
        help_text="Speaker-zone routing label for this channel",
    )

    # Issue #50: sized to hold the rack view's datalist suggestions
    # ("AVB <ch> - <processor output label>", up to ~110 chars). SQLite
    # silently accepted the old max_length=10; Postgres rejected the write,
    # so the field appeared to "reset" on Railway after each edit.
    avb_stream = models.CharField(
        max_length=120,
        blank=True,
        null=True,
        verbose_name="AVB Stream",
        help_text="AVB stream assignment"
    )
    aes_input = models.CharField(
        max_length=120, blank=True,
        verbose_name="AES Input",
        help_text="AES input assignment"
    )
    analog_input = models.CharField(
        max_length=120, blank=True,
        verbose_name="Analog Input",
        help_text="Analog input assignment"
    )

    # What is plugged into this output: one cabinet section (from the shared
    # catalogue) and how many of it are in parallel. The power plan reads
    # these; only the amp module writes them. PROTECT: a catalogue row in use
    # on a show cannot be deleted out from under it.
    cabinet_section = models.ForeignKey(
        'CabinetSection', on_delete=models.PROTECT,
        null=True, blank=True, related_name='amp_channels',
        verbose_name="Cabinet",
    )
    cabinet_quantity = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1)],
        verbose_name="Cabinets in parallel",
    )

    class Meta:
        verbose_name = "Amp Channel"
        verbose_name_plural = "Amp Channels"
        ordering = ['id']
        constraints = [
            # Issue #100 left 4-channel amps carrying 8 rows numbered
            # 1,1,2,2,3,3,4,4. The duplication is fixed at the source, but
            # nothing stopped the next bug writing the same shape, and every
            # reader of a channel list (the rack view, the Rivage export, the
            # PA cable schedule) assumes one row per channel.
            #
            # Not DEFERRABLE on purpose -- see the migration's module
            # docstring. Nothing renumbers a channel in place: the only
            # writers are Amp.setup_channels (gap-filling), Project.duplicate
            # (which clears the scaffold before copying) and the rack page's
            # inline update, which cannot touch channel_number.
            models.UniqueConstraint(
                fields=['amp', 'channel_number'],
                name='unique_amp_channel_number',
            ),
        ]
    
    def __str__(self):
        return f"{self.amp.name} - Ch{self.channel_number}"

    @property
    def cabinet_load(self):
        """The load on this output (planner.utils.cabinet_load.OutputLoad)."""
        from planner.utils.cabinet_load import output_load
        return output_load(self)

    @property
    def role_only_routing(self):
        """True on an amp with more than four channels: the CH block records
        the role (PA/LF/HF/SB) without an A-D input. An amp with no model
        keeps role + input, as before."""
        model = self.amp.amp_model
        return model is not None and model.channel_count > self.ROLE_AND_INPUT_MAX_CHANNELS

    @property
    def channel_setting_choices(self):
        """What this channel's CH select offers. A stored value outside the
        list (the amp's model changed) is kept as the last option, so the page
        shows what is saved instead of a blank."""
        choices = self.ROLE_ONLY_CHOICES if self.role_only_routing else self.ROLE_AND_INPUT_CHOICES
        if self.channel_setting and self.channel_setting not in dict(choices):
            choices = choices + [(self.channel_setting, self.channel_setting)]
        return choices

    @property
    def routing_zone(self):
        """'LF' from the CH block's 'LF_B' or 'LF'; '' with no setting."""
        return self.channel_setting.partition('_')[0]

    @property
    def routing_mismatch(self):
        """'CH 1 is routed LF, cabinet is Kara II · HF' when the CH block's
        zone and the one this output's cabinet section implies are a real
        conflict (routing_zones_conflict). '' otherwise. Display only:
        neither value is ever changed to match."""
        if not self.channel_setting or self.cabinet_section is None:
            return ''
        if not routing_zones_conflict(self.routing_zone, self.cabinet_section.routing_zone):
            return ''
        return f'CH {self.channel_number} is routed {self.routing_zone}, cabinet is {self.cabinet_section}'



# -------Amp Dividers--------
class AmpDivider(models.Model):
    """A labeled divider row that can be placed between amps in a location group"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    location = models.ForeignKey('AmpLocation', on_delete=models.CASCADE, related_name='amp_dividers')
    label = models.CharField(max_length=100, default='', blank=True)
    sort_order = models.IntegerField(default=0)

    class Meta:
        ordering = ['sort_order']

    def __str__(self):
        return f"Divider: {self.label or '---'} ({self.location})"

        # -------System Processors--------

# -------System Processors--------

class SystemProcessor(models.Model):
    """System processor devices for audio systems"""
    
    DEVICE_TYPE_CHOICES = [
        ('P1', "L'Acoustics P1"),
        ('GALAXY', 'Meyer GALAXY'),
    ]

    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    name = models.CharField(max_length=200, help_text="Device name/identifier")
    device_type = models.CharField(
        max_length=20,
        choices=DEVICE_TYPE_CHOICES,
        help_text="Type of system processor"
    )
    location = models.ForeignKey(
        Location, 
        on_delete=models.CASCADE, 
        related_name='system_processors',
        help_text="Physical location of device"
    )
    ip_address = models.GenericIPAddressField(
        blank=True, 
        null=True,
        help_text="Network IP address"
    )
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.name} ({self.get_device_type_display()})"
    
    class Meta:
        verbose_name = "System Processor"
        verbose_name_plural = "System Processors"
        ordering = ['name']  # or ['id']



# -------P1 Processor Models--------

class P1Processor(models.Model):
    """L'Acoustics P1 Processor configuration tracking"""
    system_processor = models.OneToOneField(
        SystemProcessor,
        on_delete=models.CASCADE,
        related_name='p1_config'
    )
    
    notes = models.TextField(blank=True, null=True, help_text="Additional configuration notes")
    
    def __str__(self):
        return f"P1 Config - {self.system_processor.name}"
    
    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        
        # Only create channels if this is a new P1 processor AND no channels exist yet
        if is_new and not self.inputs.exists() and not self.outputs.exists():
            from planner.connections.sources import batched
            with batched():         # 24 new outputs: one link-text rewrite
                self._create_default_channels()
    
    def _create_default_channels(self):
        """Create default P1 channels based on standard configuration"""
        # Create Inputs
        # 4 Analog inputs
        for i in range(1, 5):
            P1Input.objects.get_or_create(
                p1_processor=self,
                input_type='ANALOG',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
        
        # 4 AES inputs  
        for i in range(1, 5):
            P1Input.objects.get_or_create(
                p1_processor=self,
                input_type='AES',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
        
        # 8 AVB inputs
        for i in range(1, 9):
            P1Input.objects.get_or_create(
                p1_processor=self,
                input_type='AVB',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
        
        # Create Outputs
        # 4 Analog outputs
        for i in range(1, 5):
            P1Output.objects.get_or_create(
                p1_processor=self,
                output_type='ANALOG',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
        
        # 4 AES outputs
        for i in range(1, 5):
            P1Output.objects.get_or_create(
                p1_processor=self,
                output_type='AES',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
        
        # 8 AVB outputs
        for i in range(1, 9):
            P1Output.objects.get_or_create(
                p1_processor=self,
                output_type='AVB',
                channel_number=i,
                defaults={'label': ''}  # Blank label
            )
    
    class Meta:
        verbose_name = "P1 Processor"
        verbose_name_plural = "P1 Processors"

    @property
    def project(self):
        """Access project through SystemProcessor"""
        return self.system_processor.project    


class P1Input(models.Model):
    """P1 Input channel configuration"""
    INPUT_TYPES = [
        ('ANALOG', 'Analog'),
        ('AES', 'AES/EBU'),
        ('AVB', 'AVB'),
    ]
    
    p1_processor = models.ForeignKey(P1Processor, on_delete=models.CASCADE, related_name='inputs')
    input_type = models.CharField(max_length=10, choices=INPUT_TYPES)
    channel_number = models.PositiveIntegerField()
    label = models.CharField(max_length=100, blank=True, null=True, help_text="Channel label/name")
    # The output this input is linked to (wiring diagram, PR 2b-3).
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')

    class Meta:
        unique_together = ['p1_processor', 'input_type', 'channel_number']
        ordering = ['input_type', 'channel_number']
        verbose_name = "P1 Input"
        verbose_name_plural = "P1 Inputs"

    def __str__(self):
        return f"{self.get_input_type_display()} {self.channel_number} - {self.label or 'Unlabeled'}"


class P1Output(models.Model):
    """P1 Output channel configuration"""
    OUTPUT_TYPES = [
        ('ANALOG', 'Analog'),
        ('AES', 'AES/EBU'),
        ('AVB', 'AVB'),
    ]

    BUS_CHOICES = [(i, f'Bus {i}') for i in range(1, 9)]  # Bus 1-8
    
    p1_processor = models.ForeignKey(P1Processor, on_delete=models.CASCADE, related_name='outputs')
    output_type = models.CharField(max_length=10, choices=OUTPUT_TYPES)
    channel_number = models.PositiveIntegerField()
    label = models.CharField(max_length=100, blank=True, null=True, help_text="Channel label/name")
    assigned_bus = models.IntegerField(choices=BUS_CHOICES, blank=True, null=True, help_text="Assigned bus (1-8)")
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')
    
    class Meta:
        unique_together = ['p1_processor', 'output_type', 'channel_number']
        ordering = ['output_type', 'channel_number']
        verbose_name = "P1 Output"
        verbose_name_plural = "P1 Outputs"
    
    def __str__(self):
        bus_str = f" → Bus {self.assigned_bus}" if self.assigned_bus else ""
        return f"{self.get_output_type_display()} {self.channel_number} - {self.label or 'Unlabeled'}{bus_str}"
    

    #-------Galaxy Processor
# Add these to your models.py file after the P1Processor models

class GalaxyProcessor(models.Model):
    """Meyer GALAXY processor configuration"""
    system_processor = models.OneToOneField(
        SystemProcessor,
        on_delete=models.CASCADE,
        related_name='galaxy_config'
    )
    notes = models.TextField(blank=True, help_text="Configuration notes")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "GALAXY Processor"
        verbose_name_plural = "GALAXY Processors"
    
    def __str__(self):
        return f"GALAXY - {self.system_processor.name}"
    
    def save(self, *args, **kwargs):
        """Ensure this is only attached to GALAXY type processors"""
        if self.system_processor.device_type != 'GALAXY':
            self.system_processor.device_type = 'GALAXY'
            self.system_processor.save()
        super().save(*args, **kwargs)

    @property
    def project(self):
        """Access project through SystemProcessor"""
        return self.system_processor.project


class GalaxyInput(models.Model):
    """Input channel for Meyer GALAXY processor"""
    INPUT_TYPE_CHOICES = [
        ('ANALOG', 'Analog'),
        ('AES', 'AES/EBU'),
        ('AVB', 'AVB/Milan'),
    ]
    
    galaxy_processor = models.ForeignKey(
        GalaxyProcessor,
        on_delete=models.CASCADE,
        related_name='inputs'
    )
    input_type = models.CharField(max_length=10, choices=INPUT_TYPE_CHOICES)
    channel_number = models.PositiveIntegerField()
    label = models.CharField(max_length=100, blank=True, help_text="Channel label")
    # The output this input is linked to (wiring diagram, PR 2b-3).
    connections_in = GenericRelation('Connection', content_type_field='to_ct',
                                     object_id_field='to_id')

    class Meta:
        ordering = ['input_type', 'channel_number']
        unique_together = [['galaxy_processor', 'input_type', 'channel_number']]
        verbose_name = "GALAXY Input"
        verbose_name_plural = "GALAXY Inputs"
    
    def __str__(self):
        return f"{self.get_input_type_display()} {self.channel_number}"


class GalaxyOutput(models.Model):
    """Output channel for Meyer GALAXY processor"""
    OUTPUT_TYPE_CHOICES = [
        ('ANALOG', 'Analog'),
        ('AES', 'AES/EBU'),
        ('AVB', 'AVB/Milan'),
    ]

    galaxy_processor = models.ForeignKey(
        GalaxyProcessor,
        on_delete=models.CASCADE,
        related_name='outputs'
    )
    output_type = models.CharField(max_length=10, choices=OUTPUT_TYPE_CHOICES)
    channel_number = models.PositiveIntegerField()
    label = models.CharField(max_length=100, blank=True, help_text="Channel label")
    assigned_bus = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Assigned bus number"
    )
    destination = models.CharField(
        max_length=100,
        blank=True,
        help_text="Output destination (e.g., amp name, speaker zone)"
    )
    connections_out = GenericRelation('Connection', content_type_field='from_ct',
                                      object_id_field='from_id')
    
    class Meta:
        ordering = ['output_type', 'channel_number']
        unique_together = [['galaxy_processor', 'output_type', 'channel_number']]
        verbose_name = "GALAXY Output"
        verbose_name_plural = "GALAXY Outputs"
    
    def __str__(self):
        return f"{self.get_output_type_display()} {self.channel_number}"


class Connection(models.Model):
    """A confirmed link from one port to another (wiring diagram, PR 2b).

    Both ends are generic, so every hop can be stored in one table. Two uses
    are allowed (``PAIRS``): an amp channel's input linked to the output
    feeding it (``to`` = AmpChannel; ``from`` = P1Output / GalaxyOutput /
    DeviceOutput, PR 2b-2), and a P1 / Galaxy AES or Analog input linked to
    an I/O output or a console Aux / Matrix / Stereo output (PR 2b-3), at
    most one per input and transport. ``save()`` refuses anything else, an
    end in another project or on a template console, and a transport the
    ends cannot carry. The ends' GenericRelations delete a row with either end.

    A third use is the comms patch (``COMM_LINKS``), always with a comm
    device (``Device.kind == 'comm'``) at one end and written only by its
    page (``connections/comm_patch.py``). The row runs the way the signal
    does, and an I/O device's port is the jack the audio uses, as a console
    link's is:

      Dante Out n -> an I/O device OUTPUT     (dante; where it comes out)
      an I/O device INPUT -> Dante In n       (dante; where it goes in)
      Dante Out n -> another comm device's Dante In   (dante)
      4W n send -> an I/O device INPUT        (analog; a cable into it)
      an I/O device OUTPUT -> 4W n receive    (analog; a cable from it)

    A Dante Out and a 4W send go to one place each. A comm device's ports
    are never an amp's or a processor's source.
    """
    TRANSPORT_CHOICES = [PORT_ANALOG, PORT_AES, ('dante', 'Dante'),
                         PORT_AVB, ('madi', 'MADI'), ('speaker', 'Speaker')]
    STATUS_CHOICES = [('confirmed', 'Confirmed')]

    # model -> (path to its project id, the field naming its port type or
    # None, transports it can carry when that is fixed)
    SOURCES = {
        'p1output': ('p1_processor__system_processor__project_id', 'output_type', None),
        'galaxyoutput': ('galaxy_processor__system_processor__project_id', 'output_type', None),
        'deviceoutput': ('device__project_id', None, {'aes', 'analog'}),
        'consoleauxoutput': ('console__project_id', None, {'aes', 'analog'}),
        'consolematrixoutput': ('console__project_id', None, {'aes', 'analog'}),
        'consolestereooutput': ('console__project_id', None, {'aes', 'analog'}),
    }
    TARGETS = {
        'ampchannel': ('amp__project_id', None, {'avb', 'aes', 'analog'}),
        'p1input': ('p1_processor__system_processor__project_id', 'input_type', None),
        'galaxyinput': ('galaxy_processor__system_processor__project_id', 'input_type', None),
    }
    PAIRS = {
        'ampchannel': {'p1output', 'galaxyoutput', 'deviceoutput'},
        'p1input': {'deviceoutput', 'consoleauxoutput', 'consolematrixoutput',
                    'consolestereooutput'},
        'galaxyinput': {'deviceoutput', 'consoleauxoutput', 'consolematrixoutput',
                        'consolestereooutput'},
    }
    CONSOLE_SOURCES = {'consoleauxoutput', 'consolematrixoutput', 'consolestereooutput'}
    PROCESSOR_TRANSPORT = {'AVB': 'avb', 'AES': 'aes', 'ANALOG': 'analog'}
    # (from model, its device's kind, to model, its device's kind) -> transport
    COMM_PORTS = ('deviceinput', 'deviceoutput', 'commport')
    COMM_LINKS = {
        ('deviceoutput', 'comm', 'deviceoutput', 'io'): 'dante',
        ('deviceinput', 'io', 'deviceinput', 'comm'): 'dante',
        ('deviceoutput', 'comm', 'deviceinput', 'comm'): 'dante',
        ('commport', 'comm', 'deviceinput', 'io'): 'analog',
        ('deviceoutput', 'io', 'commport', 'comm'): 'analog',
    }

    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='connections')
    from_ct = models.ForeignKey(ContentType, on_delete=models.PROTECT, related_name='+')
    from_id = models.PositiveBigIntegerField()
    from_obj = GenericForeignKey('from_ct', 'from_id')
    to_ct = models.ForeignKey(ContentType, on_delete=models.PROTECT, related_name='+')
    to_id = models.PositiveBigIntegerField()
    to_obj = GenericForeignKey('to_ct', 'to_id')
    transport = models.CharField(max_length=10, choices=TRANSPORT_CHOICES)
    cable_type = models.CharField(max_length=40, blank=True)
    cable_id = models.CharField(max_length=40, null=True, blank=True)
    length_ft = models.PositiveIntegerField(null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='confirmed')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            UniqueConstraint(fields=['to_ct', 'to_id', 'transport'],
                             name='connection_one_feed_per_input'),
            UniqueConstraint(fields=['project', 'cable_id'], condition=Q(cable_id__isnull=False),
                             name='connection_cable_id_unique_per_project'),
        ]
        indexes = [models.Index(fields=['from_ct', 'from_id']),
                   models.Index(fields=['to_ct', 'to_id'])]

    def __str__(self):
        return f'{self.from_ct.model}:{self.from_id} → {self.to_ct.model}:{self.to_id} ({self.transport})'

    def _end(self, ct_id, pk, table):
        """(model name, project id, transports) of one end, or raise."""
        from django.core.exceptions import ValidationError
        ct = ContentType.objects.get_for_id(ct_id) if ct_id else None
        if ct is None or ct.app_label != 'planner' or ct.model not in table:
            return None
        path, type_field, transports = table[ct.model]
        fields = [path] + ([type_field] if type_field else [])
        if ct.model in self.CONSOLE_SOURCES:
            fields.append('console__is_template')
        row = ct.model_class().objects.filter(pk=pk).values(*fields).first()
        if row is None:
            raise ValidationError('A connection end does not exist.')
        if row.get('console__is_template'):
            raise ValidationError('A connection cannot come from a console template.')
        if type_field:
            transports = {self.PROCESSOR_TRANSPORT.get(row[type_field])}
        return ct.model, row[path], transports

    def _comm_end(self, ct_id, pk):
        """One end of a comms link: {model, project, device, device_kind,
        port_kind}, or None when it is not a device or comm port."""
        from django.core.exceptions import ValidationError
        ct = ContentType.objects.get_for_id(ct_id) if ct_id else None
        if ct is None or ct.app_label != 'planner' or ct.model not in self.COMM_PORTS:
            return None
        fields = ['device_id', 'device__project_id', 'device__kind']
        if ct.model == 'commport':
            fields.append('kind')
        row = ct.model_class().objects.filter(pk=pk).values(*fields).first()
        if row is None:
            raise ValidationError('A connection end does not exist.')
        return {'model': ct.model, 'project': row['device__project_id'],
                'device': row['device_id'], 'device_kind': row['device__kind'],
                'port_kind': row.get('kind', '')}

    def _check_comm(self):
        """A comms patch link (``COMM_LINKS``), or raise."""
        from django.core.exceptions import ValidationError
        source = self._comm_end(self.from_ct_id, self.from_id)
        to = self._comm_end(self.to_ct_id, self.to_id)
        if source is None or to is None:
            raise ValidationError('A connection goes to an amp channel or a processor input, '
                                  'or is a comms patch.')
        key = (source['model'], source['device_kind'], to['model'], to['device_kind'])
        transport = self.COMM_LINKS.get(key)
        if transport is None or source['device'] == to['device']:
            raise ValidationError('That is not a comms patch: one end must be a comm '
                                  "device's port and the other a port it can reach.")
        if '2w' in (source['port_kind'], to['port_kind']):
            raise ValidationError('A 2-wire port has a typed destination, not a link.')
        if source['project'] != self.project_id or to['project'] != self.project_id:
            raise ValidationError('Both ends of a connection must be in its project.')
        if self.transport != transport:
            raise ValidationError(f"{source['model']} → {to['model']} cannot carry "
                                  f'{self.transport}.')
        if source['device_kind'] == 'comm':
            # A Dante Out or a 4W send goes to one place.
            other = Connection.objects.filter(from_ct_id=self.from_ct_id, from_id=self.from_id)
            if other.exclude(pk=self.pk).exists():
                raise ValidationError('That comm port already goes somewhere.')
        if self.status not in dict(self.STATUS_CHOICES):
            raise ValidationError(f'Unknown status {self.status!r}.')

    def check_ends(self):
        """Raise ValidationError unless this is a link the module allows."""
        from django.core.exceptions import ValidationError
        to = self._end(self.to_ct_id, self.to_id, self.TARGETS)
        if to is None:
            return self._check_comm()
        source = self._end(self.from_ct_id, self.from_id, self.SOURCES)
        if source is None or source[0] not in self.PAIRS[to[0]]:
            raise ValidationError(f'A {to[0]} cannot be fed from that output.')
        if source[0] == 'deviceoutput' and DeviceOutput.objects.filter(
                pk=self.from_id, device__kind=Device.COMM).exists():
            raise ValidationError("A comm device's Dante Out cannot feed an amp or a processor.")
        if source[1] != self.project_id or to[1] != self.project_id:
            raise ValidationError('Both ends of a connection must be in its project.')
        if self.transport not in source[2] or self.transport not in to[2]:
            raise ValidationError(f'{source[0]} → {to[0]} cannot carry {self.transport}.')
        if self.status not in dict(self.STATUS_CHOICES):
            raise ValidationError(f'Unknown status {self.status!r}.')

    def save(self, *args, **kwargs):
        if self.cable_id == '':
            self.cable_id = None
        self.check_ends()
        super().save(*args, **kwargs)
            

#-----------PA Cable-------

     # Add these to your models.py file

# Add these models to your models.py file

class PAZone(models.Model):
    """A cable label (HL, FF1, ...). Shown as "Cable Label" everywhere; the
    model keeps its old PA Zone name."""

    project = models.ForeignKey(
        'Project',
        on_delete=models.CASCADE,
        null=True,  # Allow null for legacy/default zones
        blank=True
    )

    name = models.CharField(
        max_length=20, 
        help_text="Short cable label (e.g., HL, HR, FF1)"
    )
   
   
    sort_order = models.PositiveIntegerField(
        default=100,
        help_text="Order in dropdown (lower numbers appear first)"
    )
    
    # Default zone types for reference
    ZONE_TYPE_CHOICES = [
        ('MAIN', 'Main Array'),
        ('SUB', 'Subwoofer'),
        ('FILL', 'Fill'),
        ('DELAY', 'Delay'),
        ('MONITOR', 'Monitor'),
        ('CUSTOM', 'Custom'),
    ]
    zone_type = models.CharField(
        max_length=20,
        choices=ZONE_TYPE_CHOICES,
        default='CUSTOM',
        help_text="Category"
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Cable Label"
        verbose_name_plural = "Cable Labels"
        ordering = ['id']  # or ['id']
        unique_together = ['project', 'name']
    
    def __str__(self):
        return self.name
    
    @classmethod
    def create_default_zones(cls):
        """Create standard L'Acoustics zones - can be called from migration or admin"""
        default_zones = [
            ('HL', 'MAIN', 10),
            ('HR', 'MAIN', 20),
            ('HC', 'MAIN', 30),
            ('SL', 'SUB', 40),
            ('SR', 'SUB', 50),
            ('SC', 'SUB', 60),
            ('FF', 'FILL', 70),
            ('FF1', 'FILL', 71),
            ('FF2', 'FILL', 72),
            ('OFL', 'FILL', 80),
            ('OFR', 'FILL', 90),
            ('D1', 'DELAY', 100),
            ('D2', 'DELAY', 110),
            ('D3', 'DELAY', 120),
            ('LF', 'FILL', 130),
            ('UB', 'FILL', 140),
            ('BAL', 'FILL', 150),
        ]
        
        for name, zone_type, order in default_zones:
            cls.objects.get_or_create(
                name=name,
                defaults={
                    'zone_type': zone_type,
                    'sort_order': order
                }
            )


class PACableSchedule(models.Model):
    """Simple PA Cable Schedule for L'Acoustics systems"""
    
    # Standard L'Acoustics cable types - matching spreadsheet with 150' added
    CABLE_TYPE_CHOICES = [
        ('NL4_JUMPER', 'NL4 Jumper'),
        ('NL_4' , 'NL 4'),
        ('CA-COM', 'CA-COM'),
        ('SC32', 'SC32'),
        ('NL_8' , 'NL 8'),
        ('XLR' , 'XLR'),
        ('XLR_FAN' , 'XLR Fan'),
        ('AES_XLR', 'AES/EBU XLR'),
        ('L21-30', 'L21-30 Power'),
        ('EDISON_20_AMP' , 'Edison 20amp'),
    ]
    
    # Fan Out options — issue #23 follow-up: coupler types removed from this
    # dropdown and modeled as their own PACoupler entity. Couplers are not
    # fan-outs and their old presence here was muddying the aggregation.
    FAN_OUT_CHOICES = [
        ('', 'None'),
        ('NL4_Y', 'NL4 Y'),
        ('NL4_TO_2XNL2', 'NL4 to 2XNL2'),
        ('NL8_Y', 'NL8 Y'),
        ('NL4_TO_NL8', 'NL8 to 2XNL4'),
        ('NL8_TO_4XNL2', 'NL8 to 4XNL2'),
        ('DOFILL', 'DOFill'),
        ('DOSUB', 'DOSub'),
    ]
    
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    # Fields matching spreadsheet columns
    label = models.ForeignKey(
        PAZone,
        on_delete=models.SET_NULL,
        verbose_name="Cable Label",
        help_text="The label printed on the cable, e.g. HL, FF1",
        related_name='cables',
        null=True,  # Add this temporarily
        blank=True,  # Add this temporarily
    )
    
    destination = models.CharField(
        max_length=50,
        verbose_name="To",
        help_text="Speaker or fan-out destination, e.g. 'KIVA DELAY 2 & 3'",
        null=True,  # Add this temporarily
        default="",  # Add this

    )

    # One entry mode (PR 2b-1). A run goes FROM an amp or an amp rack TO a
    # typed destination (a speaker, or a fan-out to several), and can be
    # linked to the Soundvision arrays it feeds -- optional, because most
    # shows never import a report. ``amp`` wins over ``amp_location`` when
    # both are set; picking an amp fills ``amp_location`` with its rack.
    #
    # ``entry_mode`` and the single ``speaker_array`` FK are the issue #73
    # two-mode design: no longer shown or read (``speaker_array`` values
    # were copied into ``speaker_arrays`` by migration 0234). Dropped in a
    # later cleanup PR.
    ENTRY_MODE_CHOICES = [
        ('text', 'Free text'),
        ('linked', 'From Soundvision / Amps'),
    ]
    entry_mode = models.CharField(
        max_length=10,
        choices=ENTRY_MODE_CHOICES,
        default='text',
        editable=False,
    )
    speaker_array = models.ForeignKey(
        'SpeakerArray',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pa_cables',
        editable=False,
    )
    amp = models.ForeignKey(
        'Amp',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pa_cables',
        verbose_name="From amp",
        help_text="The amp this cable leaves from. Sets From amp rack to its rack.",
    )
    amp_location = models.ForeignKey(
        'AmpLocation',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pa_cables',
        verbose_name="From amp rack",
        help_text="The amp rack this cable leaves from, when no single amp is picked.",
    )
    speaker_arrays = models.ManyToManyField(
        'SpeakerArray',
        blank=True,
        related_name='pa_cable_runs',
        verbose_name="Linked speaker arrays",
        help_text="Optional: the Soundvision arrays this run feeds.",
    )

    count = models.PositiveIntegerField(
        default=1, 
        verbose_name="Count",
        help_text="Number of cable runs"
    )
    
    cable = models.CharField(
        max_length=20,
        choices=CABLE_TYPE_CHOICES,
        verbose_name="Cable",
        # Was '100_NL4', which is not one of CABLE_TYPE_CHOICES -- a row saved
        # without an explicit type carried a value no lookup recognised, so it
        # grouped under its own raw name in the summary and could not be
        # reached by the Cable filter at all. 'NL_4' is the same cable the old
        # default meant, spelled the way the choices list spells it.
        #
        # Rows already stored with the old value are left alone; every reader
        # flags an unrecognised value rather than dropping it. See
        # pa_cable_math.cable_type_label().
        default='NL_4',
    )
    
    
    notes = models.CharField(
        max_length=200, 
        blank=True, 
        null=True,
        verbose_name="Notes",
        help_text="e.g., 'Clr. 1 Top 2'"
    )
    
    drawing_ref = models.CharField(
        max_length=50, 
        blank=True, 
        null=True,
        verbose_name="Drawing Ref",
        help_text="VWX drawing dimension reference"
    )

    length = models.IntegerField(
        default=0,
        verbose_name="Length (ft)",
        help_text="Cable length per run in feet"
    )
    
    # Hidden compatibility fields (can be removed later)
    zone = models.CharField(max_length=20, blank=True, null=True, editable=False)
    cable_type = models.CharField(max_length=20, blank=True, null=True, editable=False)
    quantity = models.PositiveIntegerField(default=1, editable=False)
    length_per_run = models.DecimalField(max_digits=6, decimal_places=1, default=0, editable=False)
    service_loop = models.DecimalField(max_digits=4, decimal_places=1, default=10.0, editable=False)
    from_location = models.CharField(max_length=50, default="AMP RACK", editable=False)
    to_location = models.CharField(max_length=50, blank=True, editable=False)
    color = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        default='',
        help_text="Row background color (hex code)"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "PA Cable Entry"
        verbose_name_plural = "PA Cable Entries"  # PARENT
        ordering = ['id']
    
    @property
    def cable_label_display(self):
        return self.label.name if self.label_id else ""

    @property
    def from_display(self):
        """The amp's name, else the amp rack's."""
        if self.amp_id:
            return self.amp.name
        return self.amp_location.name if self.amp_location_id else ""

    @property
    def array_names(self):
        """Linked Soundvision arrays, by display name. Unsaved: none."""
        if not self.pk:
            return []
        return [a.display_name for a in self.speaker_arrays.all()]

    @property
    def to_display(self):
        """The typed destination, else the linked arrays' names."""
        return (self.destination or '').strip() or ', '.join(self.array_names)

    def save(self, *args, **kwargs):
        # Auto-populate hidden fields for compatibility.
        if self.amp_id:
            self.amp_location_id = self.amp.location_id
        self.zone = self.cable_label_display
        self.cable_type = self.cable
        self.quantity = self.count
        self.to_location = (self.destination or '')[:50]
        
        # Extract length from cable choice if it's a standard length
        if self.cable:
            if '150_' in self.cable:
                self.length_per_run = 150
            elif '100_' in self.cable:
                self.length_per_run = 100
            elif '75_' in self.cable:
                self.length_per_run = 75
            elif '50_' in self.cable:
                self.length_per_run = 50
            elif '25_' in self.cable:
                self.length_per_run = 25
            elif '15_' in self.cable:
                self.length_per_run = 15
            elif '10_' in self.cable:
                self.length_per_run = 10
            elif '5_' in self.cable:
                self.length_per_run = 5
            elif 'JUMPER' in self.cable:
                self.length_per_run = 3  # Standard jumper length
            else:
                self.length_per_run = 0
        
        super().save(*args, **kwargs)
    
    def __str__(self):
        label_str = self.cable_label_display or "No label"
        return f"{label_str} - {self.from_display} - {self.destination or ''} - {self.get_cable_display()}"
        
    @property
    def total_length_per_run(self):
        """Length including service loop -- legacy mirrors, no callers.

        ``length_per_run`` and ``service_loop`` are two of the
        editable=False mirrors below. ``service_loop`` is never written at
        all (it sits on its 10.0 default forever) and ``save()`` derives
        ``length_per_run`` from the *name* of the cable choice, which no
        current choice but NL4_JUMPER matches -- so for almost every row
        this returns 10.0 no matter what length the user typed. The live
        per-run length is ``length``.

        Kept so the attribute does not vanish from under anything that
        still reaches for it; do not call it from new code.
        """
        return float(self.length_per_run) + float(self.service_loop)
    
    # NOTE: a second ``total_cable_length`` used to live here, defined as
    # ``total_length_per_run * quantity`` -- mirror arithmetic on top of
    # mirror fields. It was already dead: the live definition further down
    # this class body (``count * length``) redefines the name and wins, so
    # every caller was getting the live version. Deleted rather than left
    # in place, because the correctness of the "Total Length (ft)" column
    # in the PA Cable CSV export rested on nothing but the order of two
    # methods in one file -- removing the live one would silently have
    # swapped that whole column over to (0 + 10.0) * quantity.

    @property
    def total_fan_out_count(self):
        """Total number of fan out items needed"""
        total = 0
        for fan_out in self.fan_outs.all():
            total += fan_out.quantity
        return total
    
    @property
    def fan_out_summary(self):
        """Get a summary of all fan outs (and couplers) for display"""
        # Same PK guard as PAFanOut.__str__ — reverse-FK managers need a PK.
        if not self.pk:
            return ""
        parts = []
        for fo in self.fan_outs.prefetch_related('extensions'):
            text = f"{fo.get_fan_out_type_display()} x{fo.quantity}"
            ext_parts = [
                f"+{ext.extension_cable} {ext.extension_length}' x{ext.quantity}"
                for ext in fo.extensions.all()
            ]
            if ext_parts:
                text += ", " + ", ".join(ext_parts)
            parts.append(text)
        for c in self.couplers.all():
            parts.append(f"{c.get_coupler_type_display()} x{c.quantity}")
        return ", ".join(parts)
    
    @property
    def total_cable_length(self):
        """The home run's footage: count x length.

        A linked run's links are not in this: each has its own type and
        quantity, so a total goes through ``pa_cable_math.entry_pieces``.
        """
        return self.count * self.length

    @property
    def link_summary(self):
        """"2× NL 4 25' → 2× NL4 Jumper", or "" for a run with no links."""
        if not self.pk:
            return ""
        return " → ".join(link.summary for link in self.links.all())
    

    @property
    def cable_weight_estimate(self):
        """Rough weight estimate based on cable type (lbs)"""
        weight_per_foot = {
            'NL4_JUMPER': 0.15,
            '150_NL4': 0.22,
            '100_NL4': 0.22,
            '75_NL4': 0.22,
            '50_NL4': 0.22,
            '25_NL4': 0.22,
            '15_NL4': 0.22,
            '10_NL4': 0.22,
            '5_NL4': 0.22,
            '150_NL8': 0.38,
            '100_NL8': 0.38,
            '50_NL8': 0.38,
            '25_NL8': 0.38,
            'CA-COM': 0.45,
            'AES_XLR': 0.05,
            'L14-30': 0.75,
        }
        return self.total_cable_length * weight_per_foot.get(self.cable, 0.2)   


class PAFanOut(models.Model):
            """Individual fan out entry for a cable run"""
            cable_schedule = models.ForeignKey(
                'PACableSchedule',
                on_delete=models.CASCADE,
                related_name='fan_outs'
            )
            fan_out_type = models.CharField(
                max_length=20,
                choices=PACableSchedule.FAN_OUT_CHOICES,  # Reuse existing choices
                blank=True
            )
            quantity = models.IntegerField(
                default=1,
                validators=[MinValueValidator(1)]
            )

            class Meta:
                verbose_name = "PA Fan Out"
                verbose_name_plural = "PA Fan Outs"
                ordering = ['id']  # SAFE DEFAULT

            def __str__(self):
                result = f"{self.get_fan_out_type_display()} x{self.quantity}"
                # Reverse-FK access requires a PK — Django calls __str__ on
                # unsaved instances during form validation / change logging,
                # which would otherwise raise ValueError ("'PAFanOut'
                # instance needs to have a primary key value before this
                # relationship can be used.").
                if self.pk:
                    ext_parts = [str(e) for e in self.extensions.all()]
                    if ext_parts:
                        result += " +" + ", ".join(ext_parts)
                return result


class PAFanOutExtension(models.Model):
    """Issue #23: a fan-out can have N extension cables, each with its own
    quantity. Previously this was a single (extension_cable, extension_length)
    pair on PAFanOut whose count was bound to the fan-out's quantity — which
    was wrong (one fan-out of qty 3 might use only 1 extension, etc.).
    """
    EXTENSION_CABLE_CHOICES = [
        ('NL4', 'NL4'),
        ('NL8', 'NL8'),
    ]
    # Stock is 100'/50'/25' (planner/utils/pa_cable_math). The 6' option is
    # gone with the sub-25' spools; rows stored before this still carry it
    # and are left exactly as they are -- the breakdown rounds anything
    # under 25' up to a 25'.
    EXTENSION_LENGTH_CHOICES = [
        (25, "25'"),
        (50, "50'"),
        (100, "100'"),
        (150, "150'"),
    ]

    # The cable_schedule FK is a small denormalization needed by Django
    # admin's inline machinery (admin.E202) — the inline must point at the
    # parent admin's model directly. It is kept in sync with
    # fan_out.cable_schedule in save().
    cable_schedule = models.ForeignKey(
        'PACableSchedule',
        on_delete=models.CASCADE,
        related_name='fan_out_extensions',
    )
    fan_out = models.ForeignKey(
        'PAFanOut',
        on_delete=models.CASCADE,
        related_name='extensions',
    )
    extension_cable = models.CharField(
        max_length=10,
        choices=EXTENSION_CABLE_CHOICES,
        verbose_name="Extension Cable",
    )
    extension_length = models.IntegerField(
        choices=EXTENSION_LENGTH_CHOICES,
        verbose_name="Extension Length",
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )

    class Meta:
        verbose_name = "Fan-out Extension"
        verbose_name_plural = "Fan-out Extensions"
        ordering = ['id']

    def __str__(self):
        return f"{self.extension_cable} {self.extension_length}' x{self.quantity}"

    def save(self, *args, **kwargs):
        # Keep cable_schedule pointing at the same cable as the chosen
        # fan-out so the two FKs can't drift apart even if a fan-out is
        # later reparented.
        if self.fan_out_id and self.fan_out.cable_schedule_id != self.cable_schedule_id:
            self.cable_schedule = self.fan_out.cable_schedule
        super().save(*args, **kwargs)


class PACoupler(models.Model):
    """Issue #23 follow-up: couplers used to be mixed into PAFanOut's
    FAN_OUT_CHOICES, which made aggregation noisy (a coupler isn't a
    fan-out). Modeled here as its own child of PACableSchedule so the
    cable edit page has its own 'Add Coupler' affordance.
    """
    COUPLER_TYPE_CHOICES = [
        ('NL4_COUPLER', 'NL4 Coupler'),
        ('NL8_COUPLER', 'NL8 Coupler'),
        ('CACOM_COUPLER', 'CACOM Coupler'),
    ]

    cable_schedule = models.ForeignKey(
        'PACableSchedule',
        on_delete=models.CASCADE,
        related_name='couplers',
    )
    coupler_type = models.CharField(
        max_length=20,
        choices=COUPLER_TYPE_CHOICES,
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )

    class Meta:
        verbose_name = 'PA Coupler'
        verbose_name_plural = 'PA Couplers'
        ordering = ['id']

    def __str__(self):
        return f"{self.get_coupler_type_display()} x{self.quantity}"


class PACableLink(models.Model):
    """One daisy-chain link on a PA cable run: speaker 1 to speaker 2, then
    2 to 3, and so on.

    The run itself (``PACableSchedule.length`` / ``cable``) is the home run,
    amp to the first speaker. Each link after it is its own physical cable
    with its own type and length, so it is ordered and pulled on its own:
    ``pa_cable_math.entry_pieces`` hands every total the home run and then
    each link.

    ``quantity`` is the link's own, like a fan-out's or a coupler's: the
    run's Count never multiplies it. (The form starts a new link at the
    run's Count, because two identical chains is the usual case.)

    A run is "linked" when it has links. There is no flag to disagree with
    the rows.

    ``order`` is 1..N within the run, renumbered on every save
    (``renumber``). No unique constraint: a formset that swaps two rows
    saves them one at a time, which a plain constraint refuses, and SQLite
    silently drops a deferrable one.
    """
    cable_schedule = models.ForeignKey(
        'PACableSchedule',
        on_delete=models.CASCADE,
        related_name='links',
    )
    order = models.PositiveSmallIntegerField(default=0)
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        verbose_name="Qty",
    )
    cable = models.CharField(
        max_length=20,
        choices=PACableSchedule.CABLE_TYPE_CHOICES,
        default='NL_4',
        verbose_name="Cable",
    )
    # Blank for a jumper type, which is ordered by quantity and has none.
    length = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        verbose_name="Length (ft)",
    )
    note = models.CharField(max_length=120, blank=True, default='', verbose_name="Note")

    class Meta:
        verbose_name = "Link"
        verbose_name_plural = "Links"
        ordering = ['order', 'id']

    @property
    def summary(self):
        """"2× NL 4 25'", or "2× NL4 Jumper": a jumper has no length."""
        from planner.utils import pa_cable_math
        return pa_cable_math.piece_text(self.cable, self.length, self.quantity)

    def __str__(self):
        return self.summary

    @classmethod
    def renumber(cls, cable_schedule):
        """Make the run's links 1..N, in their current order."""
        for n, link in enumerate(cls.objects.filter(cable_schedule=cable_schedule), start=1):
            if link.order != n:
                cls.objects.filter(pk=link.pk).update(order=n)
            


            #--------COMMS Sheet--------

            

class CommChannel(models.Model):


    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='comm_channels',
        help_text="Project this channel belongs to"
    )
    
    CHANNEL_TYPE_CHOICES = [
        ('4W', '4-Wire'),
        ('2W', '2-Wire'),
    ]



    """Defines available communication channels"""
    CHANNEL_TYPE_CHOICES = [
        ('4W', '4-Wire'),
        ('2W', '2-Wire'),
    ]
    
    
    channel_type = models.CharField(max_length=2, choices=CHANNEL_TYPE_CHOICES)
    channel_number = models.CharField(
        max_length=20,
        help_text="e.g., 'FS II - 1'"
    )
    name = models.CharField(
        max_length=50,
        help_text="Full channel name (e.g., 'Production', 'Audio')"
    )
    abbreviation = models.CharField(
        max_length=10,
        help_text="Short name (e.g., 'PROD', 'AUDIO')"
    )
    order = models.IntegerField(default=0, help_text="Display order")
    
    class Meta:
        verbose_name = "Comm Channel"
        verbose_name_plural = "Comm Channels"# Child
        ordering = ['id']  # or ['id']

    
    def __str__(self):
        return f"{self.channel_number} - {self.name} ({self.abbreviation})"
    
    


class CommPosition(models.Model):
    """Predefined positions for crew members"""
    name = models.CharField(max_length=100)
    order = models.IntegerField(default=0)
    project = models.ForeignKey('Project', on_delete=models.CASCADE) 
    
    class Meta:
        verbose_name = "Comm Position"
        verbose_name_plural = "Comm Positions"  # Child
        ordering = ['name']  # or ['id']
        unique_together = [['name', 'project']]
    
    def __str__(self):
        return self.name


class CommCrewName(models.Model):
    """Predefined crew names for quick selection"""
    name = models.CharField(max_length=100)
    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    
    class Meta:
        verbose_name = "Comm Crew Name"
        verbose_name_plural = "Comm Crew Names"
        # UPDATE THIS: Likely field is 'name'
        ordering = ['name'] 
        unique_together = ['name', 'project']
    
    def __str__(self):
        return self.name



class CommDeviceModel(models.Model):
    """One piece of comm hardware, as a row rather than a hard-coded choice.

    The belt pack form used to carry a `MANUFACTURER_CHOICES` list in Python,
    which meant adding a device was a code change and a migration, and the list
    could only ever describe belt packs. This table describes the *device* --
    an FSII beltpack, a key panel, a speaker station -- and the systems those
    devices run on (an Arcadia, say) are configured in COMM Config, not named
    here.

    Deliberately global rather than per-project: it is a hardware catalogue,
    the same for every show, and a project that needed its own entry would be
    describing a device, not a project. Only superusers can edit it (see
    CommDeviceModelAdmin) so one tenant cannot reshape another's dropdown.
    """

    DEVICE_TYPE_CHOICES = [
        ('WIRELESS_BP', 'Wireless Beltpack'),
        ('WIRED_BP', 'Wired Beltpack'),
        ('KEY_PANEL', 'Key Panel'),
        ('STATION', 'Speaker/Remote Station'),
    ]

    # System Type follows from the device type rather than being chosen
    # separately: a wireless beltpack is the only one of these that is not
    # cabled to the system.
    WIRELESS_DEVICE_TYPES = frozenset({'WIRELESS_BP'})

    manufacturer = models.CharField(
        max_length=80,
        help_text="Groups the dropdown, e.g. Clear-Com, RTS, Riedel",
    )
    name = models.CharField(
        max_length=120,
        verbose_name="Model",
        help_text="The device as it is written on the device, e.g. FSII-BP19",
    )
    device_type = models.CharField(
        max_length=20,
        choices=DEVICE_TYPE_CHOICES,
    )
    default_channel_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Default channel count",
        help_text="Channel keys this device carries. 0 if not known.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Unticking hides it from the dropdown without deleting it, "
                  "so devices already recorded against it keep their model.",
    )

    class Meta:
        verbose_name = "Comm Device Model"
        verbose_name_plural = "Comm Device Models"
        ordering = ['manufacturer', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['manufacturer', 'name'],
                name='unique_comm_device_model',
            ),
        ]

    def __str__(self):
        return f"{self.manufacturer} {self.name}"

    @property
    def system_type(self):
        """WIRELESS or HARDWIRED, derived from the device type."""
        return ('WIRELESS' if self.device_type in self.WIRELESS_DEVICE_TYPES
                else 'HARDWIRED')


class CommBeltPack(models.Model):
    """Belt pack assignment and configuration"""
    SYSTEM_TYPE_CHOICES = [
        ('WIRELESS', 'Wireless'),
        ('HARDWIRED', 'Hardwired'),
    ]
    
    HEADSET_CHOICES = [
        ('lw_single', 'LW Single'),
        ('hw_single', 'HW Single'),
        ('hw_double', 'HW Double'),
        ('personal', 'Personal'),
    
    ]
    
    GROUP_CHOICES = [
        ('PROD', 'Production'),
        ('AUDIO', 'Audio'),
        ('VIDEO', 'Video'),
        ('LIGHTS', 'Lighting'),
        ('STAGE', 'Stage'),
        ('', 'None'),
    ]
    

    # LEGACY. `device_model` replaced this; the column is kept, populated, and
    # out of every form so that a device whose old value did not map to a
    # catalogue row still says what it used to say. Nothing writes it any more.
    MANUFACTURER_CHOICES = [
        # Hardwired
        ('clearcom_helixnet', 'Clear-Com HelixNet'),
        ('rts_partyline', 'RTS Partyline'),
        ('rts_odin', 'RTS ODIN Matrix'),
        ('riedel_performer', 'Riedel Performer'),

        # Wireless
        ('clearcom_freespeak', 'Clear-Com FreeSpeak Edge/Icon'),
        ('clearcom_freespeak_ii', 'Clear-Com FreeSpeak II'),
        ('riedel_bolero', 'Riedel Bolero'),
        ('rad_uv1g', 'Radio Active Designs RAD'),
    ]


    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    # System type field - NEW
    system_type = models.CharField(
        max_length=10,
        choices=SYSTEM_TYPE_CHOICES,
        default='WIRELESS',
        verbose_name="System Type"
    )
    
    # Unit location for wireless systems - ForeignKey to Location
    unit_location = models.ForeignKey(
        'Location',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='comm_beltpacks',
        verbose_name="Location",
        help_text="Equipment location for this device"
    )

    device_model = models.ForeignKey(
        'CommDeviceModel',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='devices',
        verbose_name="Model",
        help_text="The device itself. System Type follows from its device type.",
    )

    # LEGACY, see MANUFACTURER_CHOICES above. Left on the model so the original
    # value survives for any device the backfill could not map; no form writes
    # it.
    manufacturer = models.CharField(
        max_length=50,
        choices=MANUFACTURER_CHOICES,
        default='clearcom_helixnet',
        blank=True,
        verbose_name="System/Manufacturer (legacy)",
        help_text="Superseded by Model."
    )

    ip_address = models.GenericIPAddressField(
        blank=True,
        null=True,
        verbose_name="IP Address",
        help_text="IP address for hardwired devices (optional)"
    )
    
    # "BP #" stopped being right when the module became Comm Devices and the
    # catalogue grew key panels and speaker stations. The column name is the
    # field's verbose_name, so renaming it here renames it on the form and in
    # the list at once rather than in two places that could disagree.
    bp_number = models.IntegerField(verbose_name="Device #")
    updated_at = models.DateTimeField(auto_now=True)
    

    # Position and Name can be either selected from dropdown or custom text
   # Position and Name - ForeignKey to dedicated models
    position = models.ForeignKey(
        'CommPosition',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='beltpacks',
        help_text="Position assignment"
    )
    name = models.ForeignKey(
        'CommCrewName',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='beltpacks',
        help_text="Crew member name"
    )
    
    headset = models.CharField(
        max_length=20, 
        choices=HEADSET_CHOICES, 
        blank=True,
        verbose_name="Headset Type"
    )
    
    
    
    audio_pgm = models.BooleanField(
        default=False, 
        verbose_name="AUDIO PGM",
        help_text="Receives audio program feed"
    )
    
    group = models.CharField(
        max_length=10, 
        choices=GROUP_CHOICES, 
        blank=True,
        help_text="Department/Group assignment"
    )
    
    checked_out = models.BooleanField(
    default=False,
    help_text="Whether this device has been checked out (Wireless only)"

    )
    
    notes = models.TextField(blank=True)
    
    class Meta:
        # "Belt Pack" stopped being the whole truth once the catalogue grew
        # key panels and speaker stations: they are the same record with a
        # different device type, so they live here rather than in a second
        # module that would duplicate the channels inline and the bulk grid.
        verbose_name = "Comm Device"
        verbose_name_plural = "Comm Devices"  # PARENT
        ordering = ['system_type', 'bp_number']
    
    def __str__(self):
        system_prefix = "W" if self.system_type == "WIRELESS" else "H"
        if self.name:
            return f"{system_prefix}-BP {self.bp_number}: {self.name}"
        return f"{system_prefix}-BP {self.bp_number}"
    
    def save(self, *args, **kwargs):
        # System Type follows from the device type, so a wireless beltpack
        # cannot end up filed as hardwired. A device whose model did not map
        # (device_model is null) keeps whatever it already had.
        if self.device_model_id:
            self.system_type = self.device_model.system_type
        # Force checked_out to False for Hardwired beltpacks
        if self.system_type == 'HARDWIRED':
            self.checked_out = False
        super().save(*args, **kwargs)

    def clean(self):
        # Add validation to prevent checked_out for Hardwired
        if self.system_type == 'HARDWIRED' and self.checked_out:
            from django.core.exceptions import ValidationError
            raise ValidationError({
                'checked_out': 'Hardwired belt packs cannot be checked out.'
            })
        super().clean()

    def get_channel_count(self):
        """Channels this device carries.

        The catalogue row is the answer when there is one. The map below is
        only still here for a device whose legacy value never mapped.
        """
        if self.device_model_id and self.device_model.default_channel_count:
            return self.device_model.default_channel_count
        channel_map = {
            'clearcom_helixnet': 24,  # Can be 4, 12, or 24
            'rts_partyline': 2,
            'rts_odin': 8,
            'riedel_performer': 4,
            'clearcom_freespeak': 8,  # Edge and Icon
            # FSII-BP: 4 channel keys plus a reply key (CLAUDE.md, verified on
            # hardware for the .cca export).
            'clearcom_freespeak_ii': 4,
            'riedel_bolero': 6,
            'rad_uv1g': 6,
        }
        return channel_map.get(self.manufacturer, 6)
    


class CommBeltPackChannel(models.Model):
    """Individual channel assignment for a belt pack"""
    beltpack = models.ForeignKey(
        'CommBeltPack',
        on_delete=models.CASCADE,
        related_name='channels'
    )
    
    # No help_text on purpose. A tabular inline renders help_text as Django's
    # icon-unknown.svg next to the column header, which on the dark theme reads
    # as a stray "?" beside "Channel #" -- and the text it was hiding,
    # "Channel number (1, 2, 3, etc.)", says nothing the header does not.
    channel_number = models.PositiveIntegerField(verbose_name="Channel #")
    
    channel = models.ForeignKey(
        'CommChannel',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Assignment"
    )
    
    class Meta:
        ordering = ['channel_number']
        unique_together = ['beltpack', 'channel_number']
        verbose_name = "Belt Pack Channel"
        verbose_name_plural = "Belt Pack Channels"
    
    def __str__(self):
        if self.channel:
            return f"Ch {self.channel_number}: {self.channel}"
        return f"Ch {self.channel_number}: (unassigned)"




#-------Mics Tracker-----



from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
import json


# ── One definition of "mic'd" ──────────────────────────────────────────────
# A mic lives in two places, because the UI has two shapes of row:
#
#   · a single-presenter RF toggles MicAssignment.is_micd
#   · a shared RF (more than one PresenterSlot) toggles PresenterSlot.is_micd,
#     radio-style — toggle_slot_micd clears every sibling slot, so at most one
#     slot per assignment is ever hot
#
# Every counter used to read only the first of those, so mic'ing a presenter
# on a shared RF moved no number at all — not the session strip, not the day
# header, not the mobile day list — and a reload "corrected" it to the same
# wrong figure. The unit being counted is the RF channel, so an assignment is
# mic'd when either flag says so, and this is the only place that decides it.
MICD_Q = Q(is_micd=True) | Q(presenter_slots__is_micd=True)


def count_micd(assignments):
    """Number of mic'd RF channels in a MicAssignment queryset.

    .distinct() matters: the join onto presenter_slots multiplies a row per
    matching slot, so a shared RF would otherwise count more than once.
    """
    return assignments.filter(MICD_Q).distinct().count()


class ShowDay(models.Model):
    """Represents a day in the show schedule"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE) 
    date = models.DateField()
    name = models.CharField(max_length=100, blank=True, help_text="Optional name for the day (e.g., 'Day 1 - Setup')")
    is_collapsed = models.BooleanField(default=False, help_text="UI state: whether this day is collapsed in the view")
    order = models.IntegerField(default=0, help_text="Display order for days")
    
    class Meta:
        verbose_name = "Day"
        verbose_name_plural = "Mic Tracker"
        ordering = ['date']
        unique_together = [['project', 'date']]

    
    def __str__(self):
        if self.name:
            return f"{self.date.strftime('%Y-%m-%d')} - {self.name}"
        return self.date.strftime('%Y-%m-%d')
    
    def get_all_mics_status(self):
        """Summary of all mics across every session in this day.

        One query pair over the whole day rather than two per session, and
        'used' comes from count_micd() so the day header can't disagree with
        the session strip under it.
        """
        assignments = MicAssignment.objects.filter(session__day=self)
        total_mics = assignments.count()
        used_mics = count_micd(assignments)

        return {
            'total': total_mics,
            'used': used_mics,
            'available': total_mics - used_mics
        }
    

    


# ========Presenters========

class Presenter(models.Model):
    name = models.CharField(max_length=200, unique=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='presenters',
        help_text="Project this presenter belongs to"
    )
    name = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    photo = models.ImageField(          # ← ADD THIS
        upload_to='presenter_photos/',
        null=True,
        blank=True,
        help_text="Presenter headshot"
    )
    # HH13, Q&A 2, A2 OS: engineers name a "presenter" after the mic and put
    # a different speaker's photo on it each session. For those, a photo
    # stays with the session and the presenter never has a headshot shown.
    # See planner.utils.presenter_photos for the display rule.
    is_mic_label = models.BooleanField(
        "Mic position — photos stay per session",
        default=False,
        help_text="Tick for a mic or position name (HH13, Q&A 2, A2 OS) whose "
                  "speaker changes between sessions: each session keeps its "
                  "own photo. Untick for a person, whose photo then shows in "
                  "every session they are in.",
    )

    class Meta:
        verbose_name = "Presenter"
        verbose_name_plural = "Presenters"  # Child of Show Mic Tracker
        ordering = ['name']

    @classmethod
    def resolve(cls, name, project_id):
        """Return the Presenter called `name` in this project, creating one
        only if nobody by that name is already there.

        Every assign/rename path used to call
        get_or_create(name=..., project_id=...), which matches the name
        EXACTLY. So "Jane Doe", "jane doe" and "Jane  Doe" each minted a new
        Presenter, and a roster that should hold one person held three — each
        with its own headshot, notes and history. Matching is therefore
        case-insensitive here, and whitespace is collapsed before comparing.

        Returns None for a blank name (callers clear the slot with that), and
        keeps the OLDEST match when a project already has duplicates, so the
        row with the history attached is the one that survives. Use
        `manage.py list_duplicate_presenters` to see what is already there.

        A new presenter whose name looks like a mic position (HH13, Q&A 2)
        starts with is_mic_label set; an existing one keeps whatever it has.
        """
        from planner.utils.mic_labels import looks_like_mic_label

        name = ' '.join((name or '').split())
        if not name or not project_id:
            return None

        existing = cls.objects.filter(
            project_id=project_id, name__iexact=name
        ).order_by('id').first()
        if existing:
            return existing

        # No unique constraint on (project, name) to lean on, so two
        # simultaneous first-time assignments of the same name can still both
        # insert. Re-check after the insert and hand back the older row so the
        # loser of that race is at least never the one we return.
        created = cls.objects.create(project_id=project_id, name=name,
                                     is_mic_label=looks_like_mic_label(name))
        return cls.objects.filter(
            project_id=project_id, name__iexact=name
        ).order_by('id').first() or created

    def retire_if_typing_orphan(self, superseded_by):
        """Delete this Presenter if it is only a half-typed version of another.

        The A2 name field saves on a 600ms pause so a name and a Mic'd toggle
        made together reach the other machine together. The cost is that
        pausing while typing "Dana" can save "Dan" first, and resolve() will
        create a Presenter for it — so without this, a slow typist fills the
        roster with D, Da, Dan.

        Deliberately narrow, because deleting a real person's record would be
        far worse than leaving a stray row. All four must hold:
          · nothing references it any more — no slots, no shared assignments
          · the new name starts with this one, i.e. it IS the prefix we just
            typed past (a genuine rename from "Bob" to "Robert" is left alone)
          · the names actually differ
          · it was created in the last two minutes, so it can only ever be a
            row from the editing burst still in progress

        Returns True if the row was removed.
        """
        import datetime
        from django.utils import timezone as _tz

        new_name = ' '.join((superseded_by or '').split()).casefold()
        old_name = ' '.join((self.name or '').split()).casefold()
        if not new_name or not old_name or old_name == new_name:
            return False
        if not new_name.startswith(old_name):
            return False
        if not self.created_at or (
                _tz.now() - self.created_at) > datetime.timedelta(minutes=2):
            return False
        if self.slots.exists() or self.shared_assignments.exists():
            return False
        # Someone put a face on it, so it is somebody's record now.
        if PresenterPhoto.objects.filter(presenter=self).exists():
            return False

        self.delete()
        return True

    @property
    def headshot_url(self):
        """URL of this presenter's headshot, or '' if there is none.

        Cheap only when the headshot row was select_related with its content
        deferred (see MicAssignment.active_slot); otherwise one small query.
        """
        try:
            return self.headshot.url
        except PresenterPhoto.DoesNotExist:
            return ''

    def __str__(self):
        return self.name    


class PresenterPhoto(models.Model):
    """A presenter's headshot. One per Presenter, so it follows them into
    every session and every slot they are put in.

    Its own table, not a column on Presenter: a presenter is loaded on every
    Mic Tracker query and the image is only wanted by the one request that
    serves it. The bytes are a normalised JPEG (see
    planner.utils.image_upload.normalize_headshot), ~20-60 KB, never the
    upload as sent.

    Tenancy is the Presenter's: it has a non-null project, and every lookup
    of this model goes through presenter__project.
    """
    presenter = models.OneToOneField(
        Presenter, on_delete=models.CASCADE, primary_key=True,
        related_name='headshot',
    )
    content = models.BinaryField()
    content_type = models.CharField(max_length=32, default='image/jpeg')
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )

    class Meta:
        verbose_name = "Presenter Photo"

    @property
    def url(self):
        """Versioned by content hash, so a browser can cache it for good and
        a replaced photo is simply a new URL."""
        from django.urls import reverse
        return (reverse('planner:presenter_photo', args=[self.presenter_id])
                + f'?v={self.sha256[:12]}')

    @classmethod
    def store(cls, presenter, raw, user=None):
        """Normalise ``raw`` and make it ``presenter``'s headshot.

        Raises planner.utils.image_upload.ImageRejected for anything that is
        not an acceptable image.
        """
        from planner.utils.image_upload import normalize_headshot

        content, content_type, width, height, digest = normalize_headshot(raw)
        photo, _ = cls.objects.update_or_create(
            presenter=presenter,
            defaults={
                'content': content, 'content_type': content_type,
                'sha256': digest, 'width': width, 'height': height,
                'updated_by': user if (user and user.is_authenticated) else None,
            },
        )
        return photo

    def __str__(self):
        return f"Photo of {self.presenter}"

class MicSession(models.Model):
    """Represents a session within a show day"""
    SESSION_TYPES = [
        ('REHEARSAL', 'Rehearsal'),
        ('KEYNOTE', 'Keynote'),
        ('PANEL', 'Panel Discussion'),
        ('BREAKOUT', 'Breakout Session'),
        ('GENERAL', 'General Session'),
        ('TECH_CHECK', 'Tech Check'),
        ('OTHER', 'Other'),
    ]
    
    day = models.ForeignKey(ShowDay, on_delete=models.CASCADE, related_name='sessions')
    name = models.CharField(max_length=200)
    session_type = models.CharField(max_length=20, choices=SESSION_TYPES, default='GENERAL')
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    
    # Configuration
    num_mics = models.IntegerField(
        default=16,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="Number of mics available for this session"
    )
    
    # Display settings
    column_position = models.IntegerField(
        default=0,
        help_text="Position in the display grid (0-2 for 3-column layout)"
    )
    order = models.IntegerField(default=0, help_text="Display order within the day")

    # Written by Mic Plan's "Send to Mic Tracker": its RF numbers are the
    # plan's packs (gaps and all), so nothing renumbers them to 1..N and no
    # 1..num_mics rows are made for it (#171).
    rf_from_plan = models.BooleanField(default=False, editable=False)

    # Optional highlight color for the session name in the Mic Tracker.
    # Blank = default styling.
    name_color = ColorField(
        blank=True,
        default='',
        help_text="Optional highlight color for the session name in the Mic Tracker. Leave blank for default styling."
    )

    class Meta:
        verbose_name = "Mic Session"
        verbose_name_plural = "Mic Sessions" # Child
        ordering = ['day', 'order']  # or ['id']

    def __str__(self):
        return f"{self.day.date.strftime('%m/%d')} - {self.name}"

    def name_text_color(self):
        """Return a readable text color ('#111' or '#fff') for the chosen
        name_color background, based on perceived luminance. Empty when no
        highlight color is set."""
        hexval = (self.name_color or '').lstrip('#')
        if len(hexval) != 6:
            return ''
        try:
            r, g, b = int(hexval[0:2], 16), int(hexval[2:4], 16), int(hexval[4:6], 16)
        except ValueError:
            return ''
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        return '#111' if luminance > 150 else '#fff'
    
    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        
        # Auto-create mic assignments if this is a new session
        if is_new and not self.rf_from_plan:
            self.create_mic_assignments()
    
    def create_mic_assignments(self):
        """Create the specified number of mic assignments for this session.

        Fills the gaps in 1..num_mics rather than appending
        ``existing_count + 1 .. num_mics``. The count-based form assumed the
        surviving rf_numbers were a gapless 1..N run; when they were not
        (a delete under ``numbering_held``, a legacy session, anything that
        left a hole) the range started past a number already in use and
        created a duplicate of it. That is now a UniqueConstraint violation,
        so the gap is computed from the numbers themselves. Same fix as
        ``Amp.setup_channels``.
        """
        existing = set(
            self.mic_assignments.values_list('rf_number', flat=True)
        )

        if self.rf_from_plan:
            # Fixed numbers: add rows above the highest, never remove any.
            top = max(existing, default=0)
            for k in range(self.num_mics - len(existing)):
                MicAssignment.objects.create(session=self, rf_number=top + k + 1)
            return

        for n in range(1, self.num_mics + 1):
            if n not in existing:
                MicAssignment.objects.create(session=self, rf_number=n)

        if any(n > self.num_mics for n in existing):
            # Remove excess assignments (from the end)
            excess = self.mic_assignments.filter(rf_number__gt=self.num_mics)
            excess.delete()

    def renumber_assignments(self):
        """Collapse MicAssignment.rf_number to consecutive 1..N and sync
        num_mics. Idempotent; returns True if anything was written.

        Two-pass via negative rf values. Pass one parks every row at a
        distinct negative (-1..-N), which no real row can hold because
        rf_number is validated >= 1; pass two writes the positives into space
        nothing occupies.

        What the second pass is and is not for
        --------------------------------------
        It is *not* what makes this safe under
        ``unique_session_rf_number``. Given distinct input -- the only kind
        the constraint permits -- one ascending pass cannot collide, and the
        proof is short: rows are taken in rf order and the target is always
        1..N, so row i's target i+1 is at or below the value c_i it already
        holds, every earlier row has already dropped to at most i, and every
        later row still holds c_j > c_i >= i+1. Nothing is ever written onto
        occupied ground. ``test_unique_numbering`` pins that property over
        every gapped subset rather than taking it on trust.

        What it does buy, cheaply, is two things worth keeping:

        * **The pre-migration repair path.** Duplicate-holding data breaks
          the proof above -- [1, 1, 2, 2] -> [1, 2, 3, 4] writes 2 onto the
          second row while two others still hold 2. That is the state issues
          #36 and #100 left behind, and repairing it is what this method and
          the ``renumber_mic_assignments`` command are for, on a database
          that has not had migration 0198 applied yet (the migration refuses
          to run until the duplicates are gone). The constraint is absent
          there, so a single pass would not *raise* -- but the negatives keep
          the method correct for that input instead of only incidentally so.
        * **Independence from iteration order.** The proof leans entirely on
          ``order_by('rf_number', 'id')``. Change that sort -- to ``id``, to
          descending, to whatever a later reader finds tidier -- and a single
          pass starts colliding on ordinary gapped data. The negatives mean
          the sort is a presentation choice, not a correctness one.

        Do not collapse this into one loop.
        """
        from django.db import transaction

        if self.rf_from_plan:
            return False
        assignments = list(
            self.mic_assignments.order_by('rf_number', 'id')
        )
        if not assignments:
            return False

        current = [a.rf_number for a in assignments]
        desired = list(range(1, len(assignments) + 1))
        if current == desired and self.num_mics == len(assignments):
            return False

        with transaction.atomic():
            for i, a in enumerate(assignments, start=1):
                a.rf_number = -i
                a.save(update_fields=['rf_number'])
            for i, a in enumerate(assignments, start=1):
                a.rf_number = i
                a.save(update_fields=['rf_number'])
            self.num_mics = len(assignments)
            self.save(update_fields=['num_mics'])
        return True

    def get_mic_usage_stats(self):
        """Statistics about mic usage in this session.

        'micd' counts RF channels via count_micd(), so a shared RF whose hot
        mic is a PresenterSlot counts exactly once. 'available' is derived
        from it rather than re-filtered, which is what let the two disagree.
        """
        assignments = self.mic_assignments.all()
        total = assignments.count()
        micd = count_micd(assignments)
        return {
            'total': total,
            'micd': micd,
            'd_mic': assignments.filter(is_d_mic=True).count(),
            'available': total - micd,
            # .distinct() for the same reason as count_micd: the M2M join
            # multiplies a row per shared presenter, so a mic shared by
            # three people was counted three times.
            'shared': assignments.filter(shared_presenters__isnull=False).distinct().count()
        }
    
    def duplicate_to_session(self, target_session):
        """Duplicate all mic assignments — with their presenter slots and
        shared presenters — from this session into target_session.

        Note: per-session MicGroups (color groups) are not carried over; the
        duplicated assignments/slots start with no group.
        """
        from django.db import transaction

        with transaction.atomic():
            for assignment in self.mic_assignments.all():
                new_assignment = MicAssignment.objects.create(
                    session=target_session,
                    rf_number=assignment.rf_number,
                    mic_type=assignment.mic_type,
                    is_micd=assignment.is_micd,
                    is_d_mic=assignment.is_d_mic,
                    active_presenter_index=assignment.active_presenter_index,
                    placement=assignment.placement,
                    sensitivity=assignment.sensitivity,
                    output_level=assignment.output_level,
                    notes=assignment.notes,
                )

                # Shared presenters live on a through model that also carries
                # per-assignment placement/order.
                for spa in assignment.shared_presenter_assignments.all():
                    SharedPresenterAssignment.objects.create(
                        mic_assignment=new_assignment,
                        presenter=spa.presenter,
                        placement=spa.placement,
                        order=spa.order,
                    )

                # Presenter slots are the source of truth for the A2 / slot UI.
                for slot in assignment.presenter_slots.all():
                    PresenterSlot.objects.create(
                        assignment=new_assignment,
                        presenter=slot.presenter,
                        order=slot.order,
                        is_active=slot.is_active,
                        mic_type=slot.mic_type,
                        placement=slot.placement,
                        sensitivity=slot.sensitivity,
                        output_level=slot.output_level,
                        notes=slot.notes,
                        photo_data=slot.photo_data,
                        is_micd=slot.is_micd,
                    )

class MicGroup(models.Model):
    GROUP_COLORS = [
        ('blue',   'Blue'),
        ('amber',  'Amber'),
        ('red',    'Red'),
        ('purple', 'Purple'),
        ('teal',   'Teal'),
    ]
    session = models.ForeignKey(MicSession, on_delete=models.CASCADE, related_name='mic_groups')
    name = models.CharField(max_length=50)
    color = models.CharField(max_length=10, choices=GROUP_COLORS, default='blue')

    def __str__(self):
        return f"{self.name} ({self.color})"               

class MicAssignment(models.Model):
    """Represents a single mic assignment within a session"""
    MIC_TYPES = [
    ('', '---'),
    ('HH', 'Handheld'),
    ('LAV', 'Lav'),
    ('HEADSET', 'Headset'),
    ('PODIUM', 'Podium'),
    ('BOOM', 'Boom'),
    ('INSTRUMENT', 'Instrument'),
]

    HEADSET_COLOR_CHOICES = [
    ('', '---'),
    ('BEIGE', 'Beige'),
    ('BROWN', 'Brown'),
    ('BLACK', 'Black'),
]

    PLACEMENT_CHOICES = [
    ('', '---'),
    ('LEFT_EAR', 'Left Ear'),
    ('RIGHT_EAR', 'Right Ear'),
    ('TIE', 'Tie'),
    ('LAV_MAGNET', 'Lav Magnet'),
    ('COLLAR', 'Collar'),
    ('HAIR_MOUNT', 'Hair Mount'),
    ('CHEEK', 'Cheek Mount'),
    ('FOREHEAD', 'Forehead'),
    ('CHEST_POCKET', 'Chest Pocket'),
    ('BELT_CLIP', 'Belt Clip'),
    ]

    SENSITIVITY_CHOICES = [
        ('', '---'),
        ('-20', '-20 dB'),
        ('-18', '-18 dB'),
        ('-15', '-15 dB'),
        ('-12', '-12 dB'),
        ('-10', '-10 dB'),
        ('-9', '-9 dB'),
        ('-6', '-6 dB'),
        ('-3', '-3 dB'),
        ('0', '0 dB'),
        ('+3', '+3 dB'),
        ('+6', '+6 dB'),
        ('+9', '+9 dB'),
        ('+12', '+12 dB'),
        ('+15', '+15 dB'),
        ('+18', '+18 dB'),
        ('+20', '+20 dB'),
    ]

    OUTPUT_LEVEL_CHOICES = [
    ('', '---'),
    ('LOW', 'Low'),
    ('MED', 'Medium'),
    ('HIGH', 'High'),
    ('0DBU', '0 dBu'),
    ('6DBU', '+6 dBu'),
    ('12DBU', '+12 dBu'),
    ('18DBU', '+18 dBu'),
    ('0DBV', '0 dBV'),
    ('6DBV', '+6 dBV'),
    ('12DBV', '+12 dBV'),
]
    
    
    
    session = models.ForeignKey(MicSession, on_delete=models.CASCADE, related_name='mic_assignments')
    rf_number = models.IntegerField(validators=[MinValueValidator(1)])
    group = models.ForeignKey(
    'MicGroup', on_delete=models.SET_NULL,
    null=True, blank=True, related_name='assignments'
)
    groups = models.ManyToManyField(
        'MicGroup', blank=True, related_name='multi_assignments'
    )

    
    # Mic details
    mic_type = models.CharField(max_length=20, choices=MIC_TYPES, blank=True)
    presenter = models.ForeignKey(
    Presenter,
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name='mic_assignments',
    help_text="Primary presenter for this mic"
)
    
    shared_presenters = models.ManyToManyField(
    Presenter,
    blank=True,
    through='SharedPresenterAssignment',
    related_name='shared_mic_assignments',
    help_text="Additional presenters sharing this mic"
)
    
    # Status checkboxes
    is_micd = models.BooleanField(default=False, verbose_name="MIC'D")
    is_d_mic = models.BooleanField(default=False, verbose_name="D-MIC")
    active_presenter_index = models.IntegerField(default=0)



    
   # A2 View — transmitter settings
    placement = models.CharField(
        max_length=20, choices=PLACEMENT_CHOICES, blank=True,
        help_text="Mic placement on primary presenter"
    )
    sensitivity = models.CharField(
        max_length=10, choices=SENSITIVITY_CHOICES, blank=True,
        help_text="Transmitter input sensitivity"
    )
    output_level = models.CharField(
        max_length=10, choices=OUTPUT_LEVEL_CHOICES, blank=True,
        help_text="Transmitter RF output level"
    )

    # Issue #74 — A2 Listen: which audio channel on the companion app's input
    # device carries this slot. Null means "same as the RF/slot number" so the
    # common 1:1 rack patch needs no data entry; override when the patch differs.
    input_channel = models.PositiveIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1)],
        help_text="Audio input channel on the Listen companion device. "
                  "Defaults to the RF/slot number when blank."
    )
    
    
    
    # Additional fields
    notes = models.TextField(blank=True)
    photo = models.ImageField(
        upload_to='presenter_photos/',
        null=True,
        blank=True,
        help_text="Presenter headshot for A2 view"
)
    last_modified = models.DateTimeField(auto_now=True)
    modified_by = models.ForeignKey(
        'auth.User', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='mic_modifications'
    )
    
    class Meta:
        verbose_name = "Mic Assignment"
        verbose_name_plural = "Mic Assignments"  # Child
        ordering = ['rf_number']
        constraints = [
            # An RF number identifies one transmitter in the room. Two rows
            # claiming RF 7 is not a display glitch -- it is two engineers
            # looking at different mics on the same channel. Issue #100's
            # duplication produced exactly that, which is why
            # cleanup_duplicate_mic_assignments exists.
            #
            # Not DEFERRABLE on purpose -- see the migration's module
            # docstring. renumber_assignments() is the only thing that
            # renumbers in place, and it is collision-free for any numbering
            # this constraint permits; its docstring carries the argument.
            models.UniqueConstraint(
                fields=['session', 'rf_number'],
                name='unique_session_rf_number',
            ),
        ]
    
    # Replace the methods section in MicAssignment class (lines 1407-1440+)

    def __str__(self):
        if self.presenter:
            return f"RF{self.rf_number:02d} - {self.presenter.name}"
        return f"RF{self.rf_number:02d}"
    
    @property
    def effective_input_channel(self):
        """Issue #74 — audio channel the Listen companion streams for this slot.
        Falls back to the RF/slot number when no explicit override is set."""
        return self.input_channel if self.input_channel else self.rf_number

    def get_all_presenters(self):
        """Return list of all presenters including shared ones"""
        presenters = []
        if self.presenter:
            presenters.append(self.presenter.name)
        if self.shared_presenters.exists():
            presenters.extend([p.name for p in self.shared_presenters.all()])
        return presenters
    
    @property
    def presenter_count(self):
        """Return the total number of presenters for this mic"""
        count = 1 if self.presenter else 0
        if self.shared_presenters.exists():
            count += self.shared_presenters.count()
        return count
    
    @property
    def current_presenter(self):
        """Get the name of the currently active presenter"""
        if self.active_presenter_index == 0:
            return self.presenter.name if self.presenter else ''
        elif self.active_presenter_index <= self.shared_presenters.count():
            shared_list = list(self.shared_presenters.all())
            return shared_list[self.active_presenter_index - 1].name
        return ''
    
    @property
    def all_presenters(self):
        """Get list of all presenters (primary + shared)"""
        presenters = []
        if self.presenter:
            presenters.append({
                'name': self.presenter.name,
                'index': 0,
                'is_active': self.active_presenter_index == 0
            })
        
        for idx, presenter in enumerate(self.shared_presenters.all(), start=1):
            presenters.append({
                'name': presenter.name,
                'index': idx,
                'is_active': self.active_presenter_index == idx
            })
        
        return presenters
    
    @property
    def has_shared_presenters(self):
        """Check if this assignment has shared presenters"""
        return self.shared_presenters.exists()
    
    @property
    def shared_count(self):
        """Count of shared presenters"""
        return self.shared_presenters.count()
    
    def get_current_presenter_name(self):
        """Get the name of the currently active presenter"""
        if self.active_presenter_index == 0:
            return self.presenter.name if self.presenter else ''

    # Get shared presenters list
        shared_list = list(self.shared_presenters.all())
    
    # active_presenter_index starts at 0 for primary, 1+ for shared
        if 0 < self.active_presenter_index <= len(shared_list):
            return shared_list[self.active_presenter_index - 1].name
        
        # Fallback to primary if index is out of range
        return self.presenter.name if self.presenter else ''
    
    def rotate_to_next_presenter(self):
        """
        Move to the next presenter in the list
        Returns True if rotation successful, False if at end
        """
        total_presenters = 1 + self.shared_presenters.count()
        
        if self.active_presenter_index < total_presenters - 1:
            self.active_presenter_index += 1
            self.is_micd = False
            self.save()
            return True
        
        return False
    
    def reset_presenter_rotation(self):
        """Reset back to primary presenter"""
        self.active_presenter_index = 0
        self.is_micd = False
        self.is_d_mic = False
        self.save()
    
    @property
    def display_presenters(self):
        """Return a formatted string of all presenters"""
        presenters = []
        if self.presenter:
            presenters.append(self.presenter.name)
        if self.shared_presenters.exists():
            presenters.extend([p.name for p in self.shared_presenters.all()])
        
        if len(presenters) == 0:
            return ""
        elif len(presenters) == 1:
            return presenters[0]
        elif len(presenters) == 2:
            return f"{presenters[0]} / {presenters[1]}"
        else:
            return f"{presenters[0]} / +{len(presenters)-1} more"
        
    @property
    def active_slot(self):
        # Issue #35: when the MicSession admin saves the inline formset it
        # may hand Django MicAssignment instances whose pk has already been
        # cleared (rows tombstoned for deletion). Touching presenter_slots
        # — a reverse FK manager — on a pk-less instance raises ValueError,
        # which then 500s the change form. Short-circuit safely instead.
        if self.pk is None:
            return None
        # photo_data deferred: the A2 card template calls this ~6 times per
        # card and only the photo zone wants the image. Undeferred, a 16-card
        # session ran 281 queries that each pulled the base64 headshot.
        # Reading .photo_data on the result still works -- one query, once.
        slots = self.presenter_slots.defer('photo_data')
        slot = slots.filter(is_active=True).first()
        if not slot:
            slot = slots.order_by('order').first()
        return slot

    @property  
    def presenter(self):
        slot = self.active_slot
        return slot.presenter if slot else None    
        

class PresenterSlot(models.Model):
    assignment = models.ForeignKey(MicAssignment, on_delete=models.CASCADE, related_name='presenter_slots')
    presenter = models.ForeignKey(Presenter, on_delete=models.SET_NULL, null=True, blank=True, related_name='slots')
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=False)
    mic_type = models.CharField(max_length=20, choices=MicAssignment.MIC_TYPES, blank=True)
    headset_color = models.CharField(max_length=10, choices=MicAssignment.HEADSET_COLOR_CHOICES, blank=True)
    placement = models.CharField(max_length=20, choices=MicAssignment.PLACEMENT_CHOICES, blank=True)
    sensitivity = models.CharField(max_length=10, choices=MicAssignment.SENSITIVITY_CHOICES, blank=True)
    output_level = models.CharField(max_length=10, choices=MicAssignment.OUTPUT_LEVEL_CHOICES, blank=True)
    notes = models.TextField(blank=True)
    photo = models.ImageField(
        upload_to='slot_photos/',
        null=True,
        blank=True,
        help_text="Photo for this presenter slot"
    )
    photo_data = models.TextField(
        null=True,
        blank=True,
        help_text="Base64 encoded photo data"
    )
    group = models.ForeignKey(
        'MicGroup',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='slot_assignments'
    )
    groups = models.ManyToManyField(
        'MicGroup', blank=True, related_name='slot_multi_assignments'
    )
    a2_group = models.ForeignKey(
        'MicGroup',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='slot_a2_assignments'
    )
    a2_groups = models.ManyToManyField(
        'MicGroup', blank=True, related_name='slot_a2_multi_assignments'
    )
    is_micd = models.BooleanField(default=False)
    

    class Meta:
        ordering = ['order']
        verbose_name = "Presenter Slot"

    def __str__(self):
        return f"Slot {self.order} - {self.presenter} on RF {self.assignment.rf_number}"       
        

class SharedPresenterAssignment(models.Model):
    """
    Through model for MicAssignment → Presenter M2M.
    Stores per-assignment placement for each shared presenter.
    """
    PLACEMENT_CHOICES = MicAssignment.PLACEMENT_CHOICES  # reuse same list

    mic_assignment = models.ForeignKey(
        MicAssignment,
        on_delete=models.CASCADE,
        related_name='shared_presenter_assignments'
    )
    presenter = models.ForeignKey(
        Presenter,
        on_delete=models.CASCADE,
        related_name='shared_assignments'
    )
    placement = models.CharField(
        max_length=20, choices=PLACEMENT_CHOICES, blank=True
    )
    order = models.IntegerField(default=0, help_text="Display order")

    class Meta:
        ordering = ['order', 'id']
        verbose_name = "Shared Presenter Assignment"
        verbose_name_plural = "Shared Presenter Assignments"

    def __str__(self):
        return f"{self.presenter.name} on RF{self.mic_assignment.rf_number}"

    
   

class MicShowInfo(models.Model):
    """Project-specific mic show configuration"""
    project = models.OneToOneField(
        Project,
        on_delete=models.CASCADE,
        related_name='mic_show_info',
        help_text="Project this configuration belongs to"
    )
    show_name = models.CharField(max_length=200, blank=True)
    venue_name = models.CharField(max_length=200, blank=True)
    ballroom_name = models.CharField(max_length=200, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    
    # Default configurations
    default_mics_per_session = models.IntegerField(default=16)
    default_session_duration = models.IntegerField(default=60, help_text="Default session duration in minutes")
    
    class Meta:
        verbose_name = "Mic Show Information"
        verbose_name_plural = "Mic Show Information"
    
    def __str__(self):
        if self.show_name:
            return f"{self.show_name} - Mic Configuration"
        return f"{self.project.name} - Mic Configuration"
    
    @property
    def duration_display(self):
        if self.start_date and self.end_date:
            return f"{self.start_date.strftime('%m/%d')}-{self.end_date.strftime('%m/%d')}"
        return ""




#-------Power Esimator--------



# Add these models to your existing planner/models.py file

class AmplifierProfile(models.Model):
    """Stores amplifier specifications for power calculations""" 
    manufacturer = models.CharField(max_length=100)
    model = models.CharField(max_length=100)
    
    # Power specifications (in watts)
    idle_power_watts = models.IntegerField(
        help_text="Idle/quiescent power draw in watts"
    )
    rated_power_watts = models.IntegerField(
        help_text="1/8 power (pink noise) in watts - typical operating power"
    )
    peak_power_watts = models.IntegerField(
        help_text="1/3 power (heavy program) in watts"
    )
    max_power_watts = models.IntegerField(
        help_text="Maximum rated power in watts"
    )
    
    # Electrical specifications
    nominal_voltage = models.IntegerField(
        choices=[(120, '120V'), (208, '208V'), (240, '240V')],
        default=208
    )
    power_factor = models.DecimalField(
        max_digits=3, decimal_places=2, default=0.95,
        help_text="Power factor (typically 0.95 for modern amps)"
    )
    efficiency = models.DecimalField(
        max_digits=3, decimal_places=2, default=0.90,
        help_text="Amplifier efficiency (typically 0.85-0.95)"
    )
    
    # Physical specifications
    channels = models.IntegerField(default=4)
    rack_units = models.IntegerField(default=2)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    
    # Lowest load one output may drive. An output whose cabinets come to
    # less is flagged on the amp module.
    min_load_ohms = models.DecimalField(
        max_digits=4, decimal_places=2, null=True, blank=True,
        verbose_name="Minimum load (Ω)",
        help_text="Lowest load per output",
    )
    min_load_source = models.CharField(max_length=300, blank=True)

    # Set when these figures are not the model's own published ones (the
    # LA7.16's are copied from the LA7.16i). The profile's name then carries
    # "(provisional)" everywhere it is shown, and the power plan prints this.
    figures_status = models.CharField(
        max_length=200, blank=True, default='',
        help_text="Blank for published figures. Otherwise why they are "
                  "provisional, e.g. 'provisional: copied from LA7.16i'",
    )

    # A plan on a split- or single-phase service warns when any of its amps
    # has this set. Set per profile, not by name, so other brands can be.
    needs_three_phase = models.BooleanField(
        default=False, verbose_name="Needs 3-phase distro",
        help_text="Power plans on a split- or single-phase service warn about this amp",
    )

    # Additional info
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Amplifier Profile"
        verbose_name_plural = "Amplifier Profiles"  # Child
        ordering = ['manufacturer', 'model']  # or ['i fields are 'manufacturer', 'model'
       
        
    def __str__(self):
        name = f"{self.manufacturer} {self.model}"
        return f"{name} (provisional)" if self.is_provisional else name

    @property
    def is_provisional(self):
        return bool(self.figures_status)
    
    # The voltage the load ratings are published at.
    REFERENCE_VOLTAGE = 230
    DERIVED_VOLTAGE_SOURCE = "derived: L-Acoustics multipliers are the 230 V ratio"

    def voltage_factor(self, voltage):
        """(multiplier, source) for mains current at ``voltage``: current at
        V = current at 230 V x multiplier.

        A multiplier the manual publishes for this model at this voltage
        (AmplifierVoltageFactor, e.g. LA8 x2.0 at 120 V) is used as printed.
        Any other voltage gets 230 / V -- the published multipliers are that
        ratio (1.15 at 200 V, 2.3 at 100 V) -- so 208 V, the plan default,
        is x1.1058. See planner.utils.power_estimate.
        """
        from planner.utils.power_estimate import voltage_multiplier
        return voltage_multiplier(self, voltage)

    def drive_capacity(self, cabinet_id):
        """This model's CabinetDriveCapacity row for a cabinet, or None.
        Reads ``drive_capacities.all()`` so a prefetch is used."""
        for row in self.drive_capacities.all():
            if row.cabinet_id == cabinet_id:
                return row
        return None

    @property
    def has_drive_table(self):
        """Any drive-capacity rows at all. Reads ``drive_capacities.all()``."""
        return bool(self.drive_capacities.all())

    def drives(self, cabinet_id):
        """False only when the drive table says this amp does not drive the
        cabinet ("—"); a cabinet the table does not list is allowed."""
        row = self.drive_capacity(cabinet_id)
        return row is None or row.is_supported

    def published_loads(self):
        """The load impedances this model's draw table has a column for,
        lowest first (empty for a table that does not depend on load)."""
        return sorted({
            r.load_ohms for r in self.load_ratings.all()
            if r.load_ohms is not None and r.mains_voltage == self.REFERENCE_VOLTAGE
        })


class AmplifierLoadRating(models.Model):
    """One row of a manufacturer's mains-draw table for an amplifier.

    L-Acoustics publishes draw per load impedance (all channels driven, at
    230 V) for 1/8 power (pink noise) and 1/3 power, plus load-independent
    standby and idle rows. Both the mains current and the power are stored as
    printed -- they are not derived from each other, because the power factor
    is not published.

    ``load_ohms`` is empty for a row that does not depend on the load:
    standby, idle, and tables that print a single column.
    """
    CONDITION_CHOICES = [
        ('standby', 'Standby'),
        ('idle', 'Idle'),
        ('eighth', '1/8 power (pink noise)'),
        ('third', '1/3 power'),
    ]

    profile = models.ForeignKey(AmplifierProfile, on_delete=models.CASCADE,
                                related_name='load_ratings')
    condition = models.CharField(max_length=10, choices=CONDITION_CHOICES)
    load_ohms = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True,
        help_text="Load per channel; blank when the figure does not depend on the load",
    )
    mains_voltage = models.IntegerField(default=230)
    current_amps = models.DecimalField(max_digits=5, decimal_places=2)
    current_is_upper_bound = models.BooleanField(
        default=False, help_text="The table prints '< x A' rather than a value",
    )
    power_watts = models.IntegerField()
    channels_driven = models.IntegerField(
        null=True, blank=True,
        help_text="Blank = all channels; set when the table footnotes fewer",
    )
    source = models.CharField(max_length=300, help_text="Document, version and page")
    source_url = models.URLField(max_length=500, blank=True, default='')
    verified = models.BooleanField(
        default=True, help_text="Untick when the figure could not be checked against the source",
    )

    class Meta:
        verbose_name = "Amplifier Load Rating"
        verbose_name_plural = "Amplifier Load Ratings"
        # Seeded in table order (standby, idle, 1/8, 1/3; high load to low).
        ordering = ['profile', 'mains_voltage', 'id']
        constraints = [
            # Two partial constraints rather than one: a plain unique
            # constraint treats every NULL load_ohms as distinct, which would
            # let a second "idle" row in.
            models.UniqueConstraint(
                fields=['profile', 'condition', 'load_ohms', 'mains_voltage'],
                condition=models.Q(load_ohms__isnull=False),
                name='unique_amp_load_rating_per_load',
            ),
            models.UniqueConstraint(
                fields=['profile', 'condition', 'mains_voltage'],
                condition=models.Q(load_ohms__isnull=True),
                name='unique_amp_load_rating_any_load',
            ),
        ]

    def __str__(self):
        load = f" @ {self.load_ohms.normalize():f} Ω" if self.load_ohms is not None else ''
        lt = '<' if self.current_is_upper_bound else ''
        return (f"{self.profile.model} {self.get_condition_display()}{load}: "
                f"{lt}{self.current_amps.normalize():f} A / {self.power_watts} W "
                f"@ {self.mains_voltage} V")


class AmplifierVoltageFactor(models.Model):
    """Mains-current multiplier for a supply voltage other than the one the
    load ratings were published at (230 V): current at V = current at 230 V
    x ``current_multiplier``. Power is unchanged."""
    profile = models.ForeignKey(AmplifierProfile, on_delete=models.CASCADE,
                                related_name='voltage_factors')
    mains_voltage = models.IntegerField()
    current_multiplier = models.DecimalField(max_digits=4, decimal_places=2)
    source = models.CharField(max_length=300)
    verified = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Amplifier Voltage Factor"
        verbose_name_plural = "Amplifier Voltage Factors"
        ordering = ['profile', '-mains_voltage']
        constraints = [
            models.UniqueConstraint(fields=['profile', 'mains_voltage'],
                                    name='unique_amp_voltage_factor'),
        ]

    def __str__(self):
        return f"{self.profile.model} @ {self.mains_voltage} V: x{self.current_multiplier}"


class CabinetModel(models.Model):
    """A loudspeaker enclosure type: the catalogue engineers pick from when
    they say what is on an amp output.

    One catalogue shared by every account, edited by superusers only (like
    AmplifierProfile). The parsed Soundvision ``SpeakerCabinet`` rows are
    instances in a prediction; this is the type they can later be matched
    against through ``soundvision_names``.
    """
    manufacturer = models.CharField(max_length=100, default='L-Acoustics')
    model = models.CharField(max_length=100)
    soundvision_names = models.CharField(
        max_length=200, blank=True, default='',
        help_text="Comma-separated names Soundvision uses for this enclosure "
                  "(e.g. 'KARA II'), for matching parsed predictions later",
    )
    is_active = models.BooleanField(
        default=True, help_text="Untick to hide from the cabinet picker",
    )
    source = models.CharField(
        max_length=200, blank=True, default='',
        help_text="Where the sections and impedances come from (document, version, page)",
    )
    # The headings the cabinet picker groups by, in picker order.
    LINE_SOURCE = 'line_source'
    CONSTANT_CURVATURE = 'constant_curvature'
    COAXIAL = 'coaxial'
    COLINEAR = 'colinear'
    SUBWOOFER = 'subwoofer'
    CATEGORY_CHOICES = [
        (LINE_SOURCE, 'Line source'),
        (CONSTANT_CURVATURE, 'Constant curvature'),
        (COAXIAL, 'Coaxial'),
        (COLINEAR, 'Colinear'),
        (SUBWOOFER, 'Subwoofer'),
    ]
    category = models.CharField(
        max_length=20, choices=CATEGORY_CHOICES, blank=True, default='',
        help_text="Heading this enclosure is listed under in the cabinet picker",
    )
    notes = models.TextField(blank=True, default='')
    sort_order = models.IntegerField(default=0)

    class Meta:
        verbose_name = "Cabinet Model"
        verbose_name_plural = "Cabinet Models"  # Child
        ordering = ['sort_order', 'manufacturer', 'model']
        constraints = [
            models.UniqueConstraint(fields=['manufacturer', 'model'],
                                    name='unique_cabinet_model'),
        ]

    def __str__(self):
        return self.model

    @property
    def is_multiway(self):
        # len(.all()) rather than .count() so a prefetch is used when present.
        return len(self.sections.all()) > 1

    @classmethod
    def picker_groups(cls, cabinets):
        """[(heading, [cabinets])] in CATEGORY_CHOICES order, keeping the
        given order within each heading. Uncategorised cabinets come last
        under "Other"."""
        order = [key for key, _ in cls.CATEGORY_CHOICES] + ['']
        labels = dict(cls.CATEGORY_CHOICES, **{'': 'Other'})
        grouped = {key: [] for key in order}
        for cabinet in cabinets:
            grouped.setdefault(cabinet.category, []).append(cabinet)
        return [(labels.get(key, key), grouped[key]) for key in grouped if grouped[key]]


class CabinetSection(models.Model):
    """One amplifier-driven section of a cabinet: what an amp output carries.

    A passive enclosure has a single 'Full range' section. An active one has a
    section per output channel of its preset (Kara II: LF, HF; K2: LF, MF,
    HF). The engineer assigns a section, not a cabinet, to each output, so
    "Kara II · LF x3" on one output is three LF sections in parallel.
    """
    cabinet = models.ForeignKey(CabinetModel, on_delete=models.CASCADE,
                                related_name='sections')
    name = models.CharField(max_length=20, help_text="e.g. LF, MF, HF, SB, Full range")
    nominal_impedance_ohms = models.DecimalField(max_digits=4, decimal_places=1)
    verified = models.BooleanField(
        default=True,
        help_text="Unticked when the impedance is inferred rather than "
                  "stated for this section in the cited source",
    )
    sort_order = models.IntegerField(default=0)

    class Meta:
        verbose_name = "Cabinet Section"
        verbose_name_plural = "Cabinet Sections"
        ordering = ['cabinet', 'sort_order', 'id']
        constraints = [
            models.UniqueConstraint(fields=['cabinet', 'name'],
                                    name='unique_cabinet_section_name'),
        ]

    # The CH-block routing zone (PA/LF/HF/SB) a section implies. PA is the
    # preset guide's channel for a passive full-range enclosure; MF and LC
    # have no zone of their own, so they imply nothing.
    ROUTING_ZONE_BY_SECTION = {'LF': 'LF', 'HF': 'HF', 'SB': 'SB', 'Full range': 'PA'}

    @property
    def routing_zone(self):
        return self.ROUTING_ZONE_BY_SECTION.get(self.name, '')

    def __str__(self):
        if not self.cabinet.is_multiway:
            return self.cabinet.model
        return f"{self.cabinet.model} · {self.name}"


class CabinetDriveCapacity(models.Model):
    """How many of a cabinet one amplifier model may drive: one cell of the
    Preset Guide's "Enclosure drive capacity per amplified controller" table
    (v25.0 pp.119-120).

    ``per_output`` is the number in parallel on one output -- enclosures for
    a passive cabinet, sections for an active one (footnote *), so it applies
    to each section of an active cabinet. ``per_amp`` is the "total" column:
    enclosures per amplified controller. Both blank is the guide's "—": the
    amp does not drive this cabinet, and the amp module leaves it out of the
    picker for that amp.

    An amp whose profile has no rows at all (the LA8 is not in the v25.0
    table) is not restricted, and a cabinet with no row on an amp that has a
    table is offered without a check.
    """
    profile = models.ForeignKey(AmplifierProfile, on_delete=models.CASCADE,
                                related_name='drive_capacities')
    cabinet = models.ForeignKey(CabinetModel, on_delete=models.CASCADE,
                                related_name='drive_capacities')
    per_output = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Most in parallel on one output (sections, for an active "
                  "cabinet). Blank = this amp does not drive the cabinet",
    )
    per_amp = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Most enclosures on the whole amp. Blank = not driven",
    )
    guide_row = models.CharField(
        max_length=60, blank=True, default='',
        help_text="The row as the guide names it (e.g. 'Kiva / Kilo')",
    )
    note = models.CharField(max_length=300, blank=True, default='',
                            help_text="A footnote that applies to this cell")
    source = models.CharField(max_length=200, help_text="Document, version and page")

    class Meta:
        verbose_name = "Cabinet Drive Capacity"
        verbose_name_plural = "Cabinet Drive Capacities"
        ordering = ['profile', 'cabinet__sort_order']
        constraints = [
            models.UniqueConstraint(fields=['profile', 'cabinet'],
                                    name='unique_cabinet_drive_capacity'),
        ]

    @property
    def is_supported(self):
        return self.per_output is not None

    def __str__(self):
        if not self.is_supported:
            return f"{self.profile.model} · {self.cabinet}: not driven"
        return f"{self.profile.model} · {self.cabinet}: {self.per_output} / {self.per_amp}"


class PowerDistributionPlan(models.Model):
    """Main power distribution planning for a show"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE) 
    show_day = models.ForeignKey(ShowDay, on_delete=models.SET_NULL, null=True, blank=True, related_name='power_plans')
    venue_name = models.CharField(max_length=200)
    
    SERVICE_TYPES = [
        ('3phase_4wire_208', '3-Phase 4-Wire 208V'),
        ('3phase_5wire_208', '3-Phase 5-Wire 208V'),
        ('3phase_4wire_240', '3-Phase 4-Wire 240/415V'),
        ('3phase_5wire_400', '3-Phase 5-Wire 230/400V'),
        ('split_phase_120_240', 'Split-Phase 120/240V'),
        ('single_phase_120', 'Single Phase 120V'),
        ('single_phase_240', 'Single Phase 240V'),
    ]
    service_type = models.CharField(max_length=50, choices=SERVICE_TYPES, default='3phase_4wire_208')
    
    available_amperage_per_leg = models.IntegerField(
        default=400,
        help_text="Total available amps per leg"
    )
    
    # Safety factors
    transient_headroom = models.DecimalField(
        max_digits=3, decimal_places=2, default=Decimal('1.25'),
        help_text="Multiplier on the estimated current for transient peaks "
                  "(1.25 = 25%, matching 80% continuous breaker loading)",
    )
    safety_margin = models.DecimalField(
        max_digits=3, decimal_places=2, default=0.80,
        help_text="Derating factor (0.8 = use only 80% of available)"
    )
    # An assumption, shown as one: every current on the plan is the
    # estimated watts / (phase-to-neutral volts x PF).
    power_factor = models.DecimalField(
        max_digits=3, decimal_places=2, default=Decimal('0.95'),
        help_text="Assumed power factor: current on a leg = watts / "
                  "(phase-to-neutral volts x PF)",
    )
    
    # Generated plans (planner.utils.power_plan_generator): one per project,
    # built from the amp module. Null = a plan built by hand.
    generated_at = models.DateTimeField(null=True, blank=True, editable=False)
    # What the rows were built from; the page compares it with the racks now.
    source_fingerprint = models.CharField(max_length=64, blank=True, default='', editable=False)
    # The programme level of a generated plan's amp rows. Hand-added rows
    # keep their own.
    programme = models.CharField(
        max_length=10, choices=POWER_PROGRAMME_CHOICES, default='normal',
        help_text="Programme level of the rows generated from the amp module",
    )
    # Consoles, processors and playback: one allowance, spread evenly across
    # the service's legs at the phase-to-neutral voltage. 0 = none.
    other_electronics_watts = models.PositiveIntegerField(
        default=2000, verbose_name="Other audio electronics (W)",
        help_text="Consoles, processors, playback; spread evenly across the legs",
    )

    # Additional info
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey('auth.User',  # Direct string reference to User model
    on_delete=models.SET_NULL, 
    null=True, 
    blank=True,
    related_name='power_plans_created'
    )
    
    class Meta:
        verbose_name = "Power Distribution Plan"
        verbose_name_plural = "Power Distribution Plans"  # PARENT
        ordering = ['-created_at']  # or ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['project'], condition=models.Q(generated_at__isnull=False),
                name='one_generated_power_plan_per_project',
            ),
        ]

    @property
    def is_generated(self):
        return self.generated_at is not None

    @property
    def legs(self):
        """The legs this plan's service has: L1-L3, L1-L2 or L1. A plan built
        by hand keeps L1-L3 whatever its service, as before."""
        from planner.utils.power_estimate import service_legs
        return service_legs(self.service_type) if self.is_generated else ['L1', 'L2', 'L3']
        
    def __str__(self):
        return f"{self.venue_name} Power Plan" if self.venue_name else f"Power Plan {self.pk}"
    
    def get_usable_amperage(self):
        """Calculate usable amperage after applying safety margin"""
        # Decimal, not float: 0.29 x 100 in floats is 28.999... and truncates to 28.
        return int(self.available_amperage_per_leg * Decimal(str(self.safety_margin)))
    
    def get_voltage(self):
        """Extract voltage from service type"""
        from planner.utils.power_estimate import plan_voltage
        return plan_voltage(self.service_type)

    def get_phase_to_neutral_voltage(self):
        """The voltage a leg's current is worked out at (120 on 208Y/120)."""
        from planner.utils.power_estimate import phase_to_neutral_voltage
        return phase_to_neutral_voltage(self.service_type)


class AmplifierAssignment(models.Model):
    """Assignment of amplifiers to a power distribution plan"""
    distribution_plan = models.ForeignKey(
        PowerDistributionPlan, 
        on_delete=models.CASCADE, 
        related_name='amplifier_assignments'
    )
    amplifier = models.ForeignKey(AmplifierProfile, on_delete=models.CASCADE)
    quantity = models.IntegerField(default=1)
    
    # Zone/location tracking
    zone = models.CharField(
        max_length=100,
        help_text="Location (e.g., FOH, Delays, Fills)"
    )
    position = models.CharField(
        max_length=100, 
        blank=True,
        help_text="Specific position within zone"
    )
    
    # Power routing
    PHASE_CHOICES = [
        ('L1', 'Phase L1/A'),
        ('L2', 'Phase L2/B'),
        ('L3', 'Phase L3/C'),
        ('AUTO', 'Auto-Balance (distribute across phases)'),
    ]
    phase_assignment = models.CharField(
        max_length=10, 
        choices=PHASE_CHOICES,
        default='AUTO'
    )
    
    # Programme level: which published figure the amp draws at. The 1/8
    # and 1/3 power rows already are programme levels, so there is no duty
    # factor on top of them (planner.utils.power_estimate).
    PROGRAMME_CHOICES = POWER_PROGRAMME_CHOICES
    programme = models.CharField(
        max_length=10, choices=PROGRAMME_CHOICES, default='normal',
    )
    # Hand-added rows have no cabinets to read, so the row says what load
    # each channel carries. Blank = the lowest load the amp's table
    # publishes, which draws the most.
    load_ohms = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True,
        verbose_name="Load per channel (Ω)",
        help_text="Blank = the lowest published load (highest draw)",
    )

    # Rows a generated plan built from the amp module: one per rack amp.
    # Regenerate replaces them; rows added by hand (generated=False) stay.
    generated = models.BooleanField(default=False, editable=False)
    source_amp = models.ForeignKey(
        'Amp', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name='power_plan_rows',
    )
    # The amp's leg when the row was generated ('' = auto). Rebalancing reads
    # this, not the amp, so an edit on the amp waits for Regenerate.
    amp_leg = models.CharField(max_length=2, blank=True, default='', editable=False)
    # Whether the amp was a spare when the row was generated. The row's figures,
    # note and programme read this, so toggling the amp waits for Regenerate.
    amp_spare = models.BooleanField(default=False, editable=False)

    # Calculated values (cached for performance)
    calculated_current_per_unit = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        help_text="Calculated current draw per amplifier"
    )
    calculated_total_current = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        help_text="Total current draw for all units"
    )
    calculated_watts_per_unit = models.IntegerField(
        null=True, blank=True,
        help_text="Estimated power per amplifier at the programme level",
    )
    
    # Additional info
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Amplifiers in Power Plan"
        verbose_name_plural = "Power Plan Amps"
        ordering = ['id']  # SAFE DEFAULT - replace with your fields like 'zone', 'position', etc.

        
    def __str__(self):
        return f"{self.zone} - {self.amplifier} x{self.quantity}"
    
    def estimate(self):
        """The Draw for one amplifier on this row (before headroom), or None
        without a profile: its watts, and the current they make on one leg at
        the plan's phase-to-neutral voltage. planner.utils.power_estimate.

        A generated row reads its amp's cabinets at the plan's programme
        level (planner.utils.power_plan_generator.row_loads), or at idle
        when the amp is a spare."""
        from planner.utils.power_estimate import plan_estimate, uniform_channel_loads
        plan = self.distribution_plan
        if self.generated:
            from planner.utils.power_plan_generator import row_loads
            loads, notes = row_loads(self)
            draw = plan_estimate(self.amplifier, self.effective_programme, loads,
                                 plan.service_type, plan.power_factor)
            if draw is not None:
                draw.notes = notes + draw.notes
            return draw
        return plan_estimate(self.amplifier, self.programme,
                             uniform_channel_loads(self.amplifier, self.load_ohms),
                             plan.service_type, plan.power_factor)

    @property
    def is_spare(self):
        """A spare as generated (amp_spare), not as the amp is now."""
        return self.generated and self.amp_spare

    @property
    def effective_programme(self):
        """The level this row is worked out at: idle for a spare amp, the
        plan's programme on any other generated row, the row's own otherwise."""
        from planner.utils.power_estimate import IDLE
        if not self.generated:
            return self.programme
        return IDLE if self.is_spare else self.distribution_plan.programme

    def get_effective_programme_display(self):
        from planner.utils.power_estimate import PROGRAMME_CHOICES
        return dict(PROGRAMME_CHOICES).get(self.effective_programme, self.effective_programme)

    @property
    def assumed_load_ohms(self):
        """The per-channel load the row is worked out at, or None (shown as
        "—") for a spare: it is counted at idle, so no load applies."""
        from planner.utils.power_estimate import assumed_load
        if self.is_spare:
            return None
        return assumed_load(self.amplifier, self.load_ohms)

    def save(self, *args, **kwargs):
        """Recalculate current draw on save: the estimate per amplifier,
        times the plan's transient headroom."""
        draw = self.estimate()
        headroom = Decimal(self.distribution_plan.transient_headroom)
        per_unit = ((draw.current * headroom).quantize(Decimal('0.01'), ROUND_HALF_UP)
                    if draw else Decimal(0))
        self.calculated_current_per_unit = per_unit
        self.calculated_total_current = per_unit * self.quantity
        self.calculated_watts_per_unit = draw.watts if draw else None
        super().save(*args, **kwargs)

    def get_power_details(self):
        """Per unit and total: estimated current (before and with headroom),
        watts, and the breaker the total would need at 125%."""
        draw = self.estimate()
        headroom = float(self.distribution_plan.transient_headroom)
        current = float(draw.current) if draw else 0.0
        watts = draw.watts if draw else 0
        per_unit = {
            'current_amps': current,
            'design_current_amps': round(current * headroom, 2),
            'watts': watts,
            'notes': draw.notes if draw else [],
            'basis': draw.basis if draw else '',
        }
        total_design = per_unit['design_current_amps'] * self.quantity
        return {
            'per_unit': per_unit,
            'total': {
                'current_amps': round(current * self.quantity, 2),
                'design_current_amps': round(total_design, 2),
                'watts': watts * self.quantity,
                'breaker_size': math.ceil(total_design * 1.25 / 10) * 10,
            },
        }


    #-------Audio Checklist----
    # The real AudioChecklist is defined further down this file, next to
    # AudioChecklistTask. A second, managed=False "dummy for the admin
    # interface" used to sit here; it was dead the moment the real model was
    # written, because the later class definition replaced it in the app
    # registry (Django only logs "Model 'planner.audiochecklist' was already
    # registered" and overwrites). All it still did was emit that warning on
    # every startup -- and, back in 2025-09, make makemigrations record the
    # table as unmanaged in 0063, which is why the migration graph never
    # created planner_audiochecklist on any backend at all. See 0063 and 0113
    # for the repair.


            #--------Prediction Module----
class SoundvisionPrediction(models.Model):
    """Main prediction file from L'Acoustics Soundvision"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE) 
    show_day = models.ForeignKey('ShowDay', on_delete=models.SET_NULL, null=True, blank=True, related_name='predictions')
    file_name = models.CharField(max_length=255)
    version = models.CharField(max_length=50, blank=True)
    date_generated = models.DateField(null=True, blank=True)
    pdf_file = models.FileField(upload_to='predictions/', blank=True, null=True)
    raw_data = models.JSONField(default=dict, blank=True)  # Store parsed data
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notes = models.TextField(blank=True)
    
    class Meta:
        verbose_name = "Soundvision Prediction"
        verbose_name_plural = "Soundvision Predictions"    
    
    def __str__(self):
        return f"{self.show_day} - {self.file_name}"
    
    @property
    def unique_array_names(self):
        """Get list of unique array base names (without symmetry suffixes)"""
        names = set()
        for array in self.speaker_arrays.all():
            # Extract base name (e.g., "KIVA II 1" from "KIVA II 1_YZ Sym")
            base_name = array.source_name.split('_')[0].strip()
            names.add(base_name)
        return sorted(list(names))

class SpeakerArray(models.Model):
    """Individual speaker array configuration"""
    CONFIGURATION_TYPES = (
        ('vertical_flown', 'Vertical, Flown Array'),
        ('vertical_ground', 'Vertical, Ground Stack'),
        ('horizontal_flown', 'Horizontal, Flown Array'),
        ('horizontal_ground', 'Horizontal, Ground Stack'),
    )
    
    BUMPER_TYPES = (
        ('KIBU-SB', 'KIBU-SB'),
        ('KIBU II', 'KIBU II'),
        ('M-BUMP', 'M-BUMP'),
        ('K1-BUMP', 'K1-BUMP'),
        ('K2-BUMP', 'K2-BUMP'),
        ('A-BUMP', 'A-BUMP'),
        ('NONE', 'No Bumper'),
    )
    
    prediction = models.ForeignKey(SoundvisionPrediction, on_delete=models.CASCADE, related_name='speaker_arrays')
    source_name = models.CharField(max_length=100)  # Full name e.g., "KIVA II 1_YZ Sym"
    array_base_name = models.CharField(max_length=100)  # Base name e.g., "KIVA II 1"
    symmetry_type = models.CharField(max_length=50, blank=True)  # e.g., "YZ Sym", "YZ Sym_YZ Sym"
    group_context = models.CharField(max_length=50, blank=True)  # Original group (MAINS, CENTER, etc) for reference
    configuration = models.CharField(max_length=50, choices=CONFIGURATION_TYPES)
    bumper_type = models.CharField(max_length=20, choices=BUMPER_TYPES)
    
    # Position data
    position_x = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    position_y = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    position_z = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    
    # Angles
    site_angle = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    azimuth = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    top_site = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    bottom_site = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    
    # Motor/Rigging data
    num_motors = models.IntegerField(default=1)
    front_pickup_position = models.CharField(max_length=100, blank=True)
    rear_pickup_position = models.CharField(max_length=100, blank=True)
    front_motor_load_lb = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    rear_motor_load_lb = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    
    # Weight data
    total_weight_lb = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    enclosure_weight_lb = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    
    # Dimensions
    bottom_elevation = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, )
    spatial_dimensions = models.CharField(max_length=100, blank=True)  # "X; Y; Z"
    
    # For KARA - MBar hole position
    mbar_hole = models.CharField(max_length=10, blank=True)  # "A" or "B"
    
    # Calculated fields
    is_single_point = models.BooleanField(default=False)
    bumper_angle = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Speaker Array"
        verbose_name_plural = "Speaker Arrays"  # Child
        ordering = ['prediction', 'array_base_name']  #
    
    def __str__(self):
        return f"{self.source_name} ({self.prediction.show_day})"
    
    @property
    def display_name(self):
        """Display name for the array"""
        # If it has symmetry, show it
        if self.symmetry_type:
            position = "L" if self.position_x and self.position_x < 0 else "R"
            return f"{self.array_base_name} - {position}"
        return self.array_base_name

    @property
    def cabinet_list(self):
        """Ordered speakers in this array for the PA cable reference panel.

        Issue #73 (Phase 2): a linked PA cable lists each speaker in its array
        (e.g. KARA II 1 / KARA II 2 / KARA II 3, top to bottom) next to the
        cable assigned to the array.

        A single speaker (``is_single_point``) has no child cabinet rows — the
        array itself *is* the speaker — so fall back to listing it once.
        """
        cabinets = list(self.cabinets.order_by('position_number', 'id'))
        if cabinets:
            return [
                {
                    'position': c.position_number,
                    'model': c.speaker_model,
                    'label': f"{c.speaker_model} {c.position_number}",
                }
                for c in cabinets
            ]
        return [{
            'position': 1,
            'model': self.array_base_name,
            'label': self.array_base_name,
        }]
    
    @property
    def trim_height(self):
        """Bottom trim height in feet"""
        return self.bottom_elevation if self.bottom_elevation else None
    
    @property
    def trim_height_display(self):
        """Formatted trim height display"""
        if self.bottom_elevation:
            feet = int(self.bottom_elevation)
            inches = int((float(self.bottom_elevation) - feet) * 12)
            return f"{feet}' {inches}\""
        return "N/A"
    
    @property
    def total_motor_load(self):
        """Total motor load in pounds"""
        if self.front_motor_load_lb and self.rear_motor_load_lb:
            return self.front_motor_load_lb + self.rear_motor_load_lb
        elif self.total_weight_lb:
            return self.total_weight_lb
        return None
    
    @property
    def rigging_display(self):
        """Display string for rigging configuration"""
        if self.is_single_point:
            if self.front_pickup_position:
                # Extract hole number from position string
                hole = self.front_pickup_position.split(':')[0] if ':' in self.front_pickup_position else self.front_pickup_position
                return f"Hole {hole}"
            return "Single Point"
        else:
            if self.bumper_angle is not None:
                return f"Bumper {self.bumper_angle}°"
            return "Dual Point"
    
    @property
    def is_kara(self):
        """Check if this is a KARA array"""
        return 'KARA' in self.array_base_name.upper()
    
    def calculate_bumper_angle(self):
        """Calculate bumper angle for dual-point rigging"""
        if self.num_motors == 2 and self.top_site is not None:
            # For dual-point, bumper angle is typically the negative of the array site angle
            self.bumper_angle = -self.top_site
        else:
            self.bumper_angle = None
        return self.bumper_angle
    
    def parse_array_name(self):
        """Parse the source name to extract base name and symmetry"""
        parts = self.source_name.split('_')
        self.array_base_name = parts[0].strip()
        if len(parts) > 1:
            self.symmetry_type = '_'.join(parts[1:]).strip()
        else:
            self.symmetry_type = ''

class SpeakerCabinet(models.Model):
    """Individual speaker cabinet in an array"""
    SPEAKER_MODELS = (
        ('KIVA II', 'KIVA II'),
        ('KARA II', 'KARA II'),
        ('K1', 'K1'),
        ('K2', 'K2'),
        ('K3', 'K3'),
        ('A10', 'A10 (Focus/Wide)'),
        ('A15', 'A15 (Focus/Wide)'),
        ('ARCS', 'ARCS (Focus/Wide)'),
        ('SB15M', 'SB15M'),
        ('SB18', 'SB18'),
        ('SB28', 'SB28'),
        ('KS21', 'KS21'),
        ('KS28', 'KS28'),
    )
    
    PANFLEX_OPTIONS = (
        ('55/55', '55°/55°'),
        ('55/35', '55°/35°'),
        ('35/55', '35°/55°'),
        ('35/35', '35°/35°'),
        ('70/70', '70°/70°'),
        ('110/110', '110°/110°'),
        ('FOCUS', 'Focus'),
        ('WIDE', 'Wide'),
    )
    
    array = models.ForeignKey(SpeakerArray, on_delete=models.CASCADE, related_name='cabinets')
    position_number = models.IntegerField()  # Position in array (1 = top)
    speaker_model = models.CharField(max_length=20, choices=SPEAKER_MODELS)
    
    # Angles
    angle_to_next = models.DecimalField(max_digits=5, decimal_places=1, default=0)  # Angle between this and next cabinet
    site_angle = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)  # Absolute site angle
    
    # Position
    top_z = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    bottom_z = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    
    # KARA specific
    panflex_setting = models.CharField(max_length=10, choices=PANFLEX_OPTIONS, blank=True)
    
    class Meta:
        verbose_name = "Speaker Cabinet"
        verbose_name_plural = "Speaker Cabinets" # Child
        ordering = ['id']  #
    
    def __str__(self):
        angle_str = f" ({self.angle_to_next}°)" if self.angle_to_next is not None else ""
        panflex_str = f" [{self.panflex_setting}]" if self.panflex_setting else ""
        return f"#{self.position_number} {self.speaker_model}{angle_str}{panflex_str}"            
    


    #------Invitation Module----

    import uuid
from django.utils import timezone


class Invitation(models.Model):
    """
    Stores project invitations sent to users via email.
    Users click the unique link to accept and become ProjectMembers.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('declined', 'Declined'),
        ('expired', 'Expired'),
        # The account that accepted it was deleted (planner.signals).
        ('revoked', 'Revoked'),
    ]
    
    ROLE_CHOICES = [
        ('editor', 'Editor'),
        ('viewer', 'Viewer'),
    ]
    
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='invitations'
    )
    email = models.EmailField()
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='viewer')
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    
    invited_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='members_invite'
    )
    invited_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-invited_at']
        # One live invitation per address per project. Only pending ones: a
        # constraint over every status stopped a second invite to the same
        # address from ever being accepted, expired or revoked.
        constraints = [
            UniqueConstraint(
                fields=['project', 'email'], condition=Q(status='pending'),
                name='invitation_one_pending_per_email'),
        ]
    
    def __str__(self):
        return f"{self.email} invited to {self.project.name} as {self.role}"
    
    def is_valid(self):
        """Check if invitation is still valid (pending and not expired)"""
        if self.status != 'pending':
            return False
        # Invitations expire after 7 days
        expiry_date = self.invited_at + timezone.timedelta(days=7)
        if timezone.now() > expiry_date:
            self.status = 'expired'
            self.save()
            return False
        return True
    
    def accept(self, user):
        """Put ``user`` on the project with this invitation's role.

        Always leaves a ProjectMember behind. It used to return True without
        one when an older invitation for the same project and address had
        already been accepted (it deleted itself as a "duplicate"), so a
        re-invited user saw "Welcome" and still couldn't open the project.
        A user who is already on the project keeps their role.
        """
        if self.status == 'accepted':
            return True
        if not self.is_valid():
            return False
        if user.email.lower() != self.email.lower():
            return False

        with transaction.atomic():
            if self.project.owner_id != user.id:
                ProjectMember.objects.get_or_create(
                    project=self.project, user=user,
                    defaults={'role': self.role, 'invited_by': self.invited_by})
            self.status = 'accepted'
            self.accepted_at = timezone.now()
            self.save()
        return True
    


 # Add these models to your models.py file

class AudioChecklist(models.Model):
    """Audio checklist section (FOH, A2, Video) linked to a project"""
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='audio_checklists')
    name = models.CharField(max_length=100)  # e.g., "FOH Check List", "A2 Check List"
    # Issue #55: number of day columns shown for daily tasks (add/subtract days).
    num_days = models.PositiveIntegerField(default=4)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Audio Checklist"
        verbose_name_plural = "Audio Checklists"
        unique_together = ['project', 'name']
        ordering = ['name']
    
    def __str__(self):
        return f"{self.project.name} - {self.name}"
    
    @classmethod
    def create_default_checklists(cls, project):
        """Create default checklists with pre-populated tasks for a project"""
        default_data = {
            'FOH Check List': {
                'setup': [
                    'Load latest console file',
                    'Verify Dante Devices',
                    'Verify Dante Patch on console in & out',
                    'Verify Dante RF',
                    'Verify Analog RF',
                    'Verify PA zones',
                    'Verify Lobby feeds VO/Plybk/Mix',
                    'Verify Caption feed',
                    'Verify Translate feed',
                    'Primary FOH Audio PB I/O',
                    'Verify Smaaart I/O',
                    'Verify Reaper VOG I/O',
                    'Verify multitrack I/O',
                    'Backup Audio PB I/O',
                    'Rec LUFS Meter calibration',
                    'VOG mic',
                    'Ducker with VOG mic and VOs',
                    'Copy Comp Settings to Rec Plybck Buss',
                    'Set DANSE & 4045 in Record Groups',
                    'Upload and verify VOs and POs',
                    'Level out VOs & POs',
                    'Verify Audience Mics',
                    'Verify DS Spare Mic',
                ],
                'daily': [
                    'PA Zone check',
                    'Verify FOH play backs',
                    'Verify Video play backs',
                    'Verify GFX lines',
                    'Verify REC feeds',
                    'Verify Streaming/Web feeds',
                    'Verify ASL feeds',
                    'Verify Translate feed',
                    'Verify Caption feed',
                    'Line check all RF',
                    'Line Check PODs',
                    'Line Check VOG',
                    'Line Check Audience mics',
                    'Line Check talent I/O',
                    'Verify multitrack I/O',
                ],
            },
            'A2 Check List': {
                'setup': [
                    'RF input Analog',
                    'Frequency Coordination GS',
                    'Frequency Coordination event',
                    'RF set to +12',
                    'RF no offset',
                    'Verify RF Lavs have same capsules',
                    'Verify headsets have same capsule',
                    'Check LAV/HS connectors & cables',
                    'Have sufficient batteries',
                    'Comms wired and wireless',
                    'No latching on comms unless requested',
                    'Transceiver Firmware',
                    'Verify comm ISOs',
                    'Verify comms Stage Announce (SA)',
                    'Verify program (PGM) to comms',
                    'Camera Coms via Triax',
                    'Wireless amp control',
                ],
                'daily': [
                    'Verify RF and Frequencies',
                    'Verify Comm Transceivers/system',
                    'Re-battery all RF',
                    'Verify session mic list',
                    'Verify Amp control',
                    'Verify Workbench control',
                ],
            },
            'Prep Check List': {
                'setup': [
                    'Patch Console',
                    'Dante Network- All Devices including FOH Playback',
                    'Burn in Dante Network overnight',
                    'Line Check Inputs',
                    'Line Check Outputs',
                    'Re-Initialize all Amps',
                    'Verify all amps on LANET',
                    'Update Amps',
                    'Verfy all amps in Redundant',
                    'Check Network with Milan Manager Software',
                    'Wire & LABEL Amp Analogue Inputs',
                    'Label Tops of Amp Racks with Location',
                    'Label Fronts of Amps',
                    'Pack all Prep cables in cube case-including Network, Analogue, and Ethercon (Dante Network)',
                ],
                'daily': [],
            },
        }
        
        for checklist_name, tasks in default_data.items():
            checklist, created = cls.objects.get_or_create(
                project=project,
                name=checklist_name
            )
            
            if created:
                # Add setup tasks
                for order, task_name in enumerate(tasks['setup']):
                    AudioChecklistTask.objects.create(
                        checklist=checklist,
                        task=task_name,
                        task_type='setup',
                        sort_order=order
                    )
                
                # Add daily tasks
                for order, task_name in enumerate(tasks['daily']):
                    AudioChecklistTask.objects.create(
                        checklist=checklist,
                        task=task_name,
                        task_type='daily',
                        sort_order=order
                    )
        
        return cls.objects.filter(project=project)


class AudioChecklistTask(models.Model):
    """Individual task in an audio checklist"""
    TASK_TYPE_CHOICES = [
        ('setup', 'Setup (One-Time)'),
        ('daily', 'Daily'),
    ]
    
    STATUS_CHOICES = [
        ('not-started', 'Not Started'),
        ('in-progress', 'In Progress'),
        ('complete', 'Complete'),
        ('na', 'N/A'),
    ]
    
    STAGE_CHOICES = [
        ('', '-'),
        ('Pre-Production', 'Pre-Production'),
        ('Load-In', 'Load-In'),
    ]
    
    checklist = models.ForeignKey(AudioChecklist, on_delete=models.CASCADE, related_name='tasks')
    task = models.CharField(max_length=255)
    task_type = models.CharField(max_length=10, choices=TASK_TYPE_CHOICES, default='setup')
    stage = models.CharField(max_length=20, choices=STAGE_CHOICES, default='', blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    
    # Status for each day (for setup tasks, only day1 is used)
    day1_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not-started')
    day2_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not-started')
    day3_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not-started')
    day4_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not-started')

    # Issue #55: per-day statuses for daily tasks, keyed by day number as a
    # string, e.g. {"1": "complete", "2": "not-started"}. Supports an arbitrary
    # number of days (add/subtract). Setup tasks keep using day1_status.
    day_statuses = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Audio Checklist Task"
        verbose_name_plural = "Audio Checklist Tasks"
        ordering = ['checklist', 'task_type', 'sort_order']
    
    def __str__(self):
        return f"{self.checklist.name} - {self.task}"



class AudioChecklistTemplate(models.Model):
    """A saved checklist template that can be loaded into any project.

    Templates are scoped to the user who created them (``created_by``), not to
    a single project, so an engineer can save a template on one show and load
    it into any of their other shows. ``project`` records where the template
    was first saved and is retained for reference only.
    """
    project = models.ForeignKey(
        'Project', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='checklist_templates'
    )
    name = models.CharField(max_length=100)
    created_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='checklist_templates'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Checklist Template"
        verbose_name_plural = "Checklist Templates"
        ordering = ['name']

    def __str__(self):
        return self.name


class AudioChecklistTemplateTask(models.Model):
    """A single task stored in a checklist template."""
    TASK_TYPE_CHOICES = [
        ('setup', 'Setup (One-Time)'),
        ('daily', 'Daily'),
    ]
    SECTION_CHOICES = [
        ('FOH', 'FOH'),
        ('A2', 'A2'),
        ('Prep', 'Prep'),
    ]
    STAGE_CHOICES = [
        ('', '-'),
        ('Pre-Production', 'Pre-Production'),
        ('Load-In', 'Load-In'),
    ]

    template = models.ForeignKey(AudioChecklistTemplate, on_delete=models.CASCADE, related_name='tasks')
    task = models.CharField(max_length=255)
    section = models.CharField(max_length=10, choices=SECTION_CHOICES, default='FOH')
    task_type = models.CharField(max_length=10, choices=TASK_TYPE_CHOICES, default='setup')
    stage = models.CharField(max_length=20, choices=STAGE_CHOICES, default='', blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Template Task"
        verbose_name_plural = "Template Tasks"
        ordering = ['template', 'section', 'task_type', 'sort_order']

    def __str__(self):
        return f"{self.template.name} - {self.section} - {self.task}"

# ============================================================
# COMM CONFIG MODULE - Base Station Configuration Editor
# ============================================================
# Models for offline programming of Clear-Com Arcadia,
# FreeSpeak, and HelixNet base stations.
# Produces .cca config files for upload to hardware.
# ============================================================


class CommConfig(models.Model):
    """
    Top-level configuration for a Clear-Com base station.
    Each config can be exported as a .cca file.
    """
    DEVICE_TYPE_CHOICES = [
        ('arcadia', 'Clear-Com Arcadia'),
        ('freespeak', 'Clear-Com FreeSpeak II'),
        ('helixnet', 'Clear-Com HelixNet'),
    ]

    WIRELESS_REGION_CHOICES = [
        (0, 'US/Canada'),
        (1, 'Europe'),
        (2, 'Japan'),
        (3, 'Australia'),
        (4, 'Brazil'),
        (5, 'China'),
    ]

    BATTERY_TYPE_CHOICES = [
        ('Alkaline', 'Alkaline'),
        ('NiMH', 'NiMH'),
        ('Lithium', 'Lithium'),
    ]

    ROLE_SORTING_CHOICES = [
        ('RoleNumber', 'By Role Number'),
        ('RoleName', 'By Role Name'),
    ]

    ANTENNA_CONNECTOR_CHOICES = [
        ('rj45', 'RJ45'),
        ('fiber', 'Fiber'),
    ]

    project = models.ForeignKey('Project', on_delete=models.CASCADE)
    name = models.CharField(
        max_length=100,
        help_text="Configuration name (e.g., 'GJS Corporate Template')"
    )
    is_template = models.BooleanField(default=False)
    template_name = models.CharField(max_length=100, blank=True)
    device_type = models.CharField(
        max_length=20,
        choices=DEVICE_TYPE_CHOICES,
        default='arcadia',
    )

    # System identifiers
    system_id = models.CharField(
        max_length=8,
        blank=True,
        help_text="8-char system ID (auto-generated or from imported .cca)"
    )
    hardware_id = models.CharField(
        max_length=8,
        blank=True,
        help_text="Hardware MAC ID from unit (e.g., ff080f1f)"
    )

    # Device settings
    wireless_region = models.IntegerField(
        choices=WIRELESS_REGION_CHOICES,
        default=0,
    )
    wireless_id = models.CharField(max_length=3, blank=True)
    admin_pin = models.CharField(max_length=4, default='1111')
    ota_pin = models.CharField(max_length=4, default='0000')
    display_brightness = models.IntegerField(default=170)
    touch_sensitivity = models.IntegerField(default=1)
    battery_type = models.CharField(
        max_length=10,
        choices=BATTERY_TYPE_CHOICES,
        default='Alkaline',
    )
    dsp_plc_state = models.BooleanField(default=False, verbose_name="DSP PLC")
    disable_http = models.BooleanField(default=False)
    role_sorting = models.CharField(
        max_length=20,
        choices=ROLE_SORTING_CHOICES,
        default='RoleNumber',
    )
    antenna_0_connector = models.CharField(
        max_length=10,
        choices=ANTENNA_CONNECTOR_CHOICES,
        default='rj45',
        verbose_name="Antenna Port 0"
    )
    antenna_1_connector = models.CharField(
        max_length=10,
        choices=ANTENNA_CONNECTOR_CHOICES,
        default='rj45',
        verbose_name="Antenna Port 1"
    )

    # Factory hardware skeleton for .cca reconstruction
    factory_base_json = models.JSONField(blank=True, default=dict)

    # Admin credentials
    admin_username = models.CharField(max_length=50, default='admin')
    admin_password_hash = models.CharField(max_length=100, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "COMM Configuration"
        verbose_name_plural = "Comm Configurations"
        ordering = ['-modified_at']

    def __str__(self):
        return f"{self.name} ({self.get_device_type_display()})"

    def save(self, *args, **kwargs):
        if not self.system_id:
            self.system_id = uuid.uuid4().hex[:8]
        super().save(*args, **kwargs)


class CommConfigPartyline(models.Model):
    """Partyline (communication channel) in the configuration."""
    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='partylines')
    channel_number = models.IntegerField()
    label = models.CharField(max_length=20)
    helixnet_enabled = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Config Partyline"
        verbose_name_plural = "Config Partylines"
        ordering = ['channel_number']
        unique_together = ['config', 'channel_number']

    def __str__(self):
        return f"Ch {self.channel_number}: {self.label}"


class CommConfigRole(models.Model):
    """Role definition — keyset assignments for a beltpack/panel position."""
    DEVICE_TYPE_CHOICES = [
        ('FSII-BP', 'FreeSpeak II Beltpack'),
        ('E-BP', 'FreeSpeak Edge Beltpack'),
        ('HBP-2X', 'HelixNet Beltpack (2-key)'),
        ('HMS-4X', 'HMS Station (4-key)'),
        ('HRM-4X', 'HRM Remote (4-key)'),
        ('V12', 'V-Panel 12 Key'),
        ('V24', 'V-Panel 24 Key'),
        ('V32', 'V-Panel 32 Key'),
    ]

    MIC_TYPE_CHOICES = [
        ('automatic', 'Automatic'),
        ('dynamic', 'Dynamic'),
        ('dynamic_0', 'Dynamic (0dB)'),
        ('electret', 'Electret'),
    ]

    SIDETONE_CONTROL_CHOICES = [
        ('tracking', 'Tracking'),
        ('fixed', 'Fixed'),
    ]

    DISPLAY_BRIGHTNESS_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
    ]

    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='roles')
    role_number = models.IntegerField()
    device_type = models.CharField(max_length=10, choices=DEVICE_TYPE_CHOICES)
    label = models.CharField(max_length=20)
    description = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_default = models.BooleanField(default=False)

    # Audio settings
    sidetone_gain = models.FloatField(default=-9.6)
    sidetone_control = models.CharField(max_length=10, choices=SIDETONE_CONTROL_CHOICES, default='tracking')
    headphone_limit = models.IntegerField(default=0)
    headphone_gain = models.IntegerField(default=0)
    mic_type = models.CharField(max_length=20, choices=MIC_TYPE_CHOICES, default='automatic')
    master_volume = models.FloatField(default=-9.6)

    # Display
    display_brightness = models.CharField(max_length=10, choices=DISPLAY_BRIGHTNESS_CHOICES, default='high')

    # Device-type-specific settings
    extended_settings = models.JSONField(blank=True, default=dict)

    class Meta:
        verbose_name = "Config Role"
        verbose_name_plural = "Config Roles"
        ordering = ['is_default', 'role_number']
        unique_together = ['config', 'role_number']

    def __str__(self):
        return f"{self.label} ({self.get_device_type_display()})"

    @property
    def max_keysets(self):
        limits = {
            'FSII-BP': 5, 'E-BP': 9, 'HBP-2X': 2,
            'HMS-4X': 4, 'HRM-4X': 4,
            'V12': 12, 'V24': 24, 'V32': 32,
        }
        return limits.get(self.device_type, 4)


class CommConfigKeyset(models.Model):
    """Single key/button assignment on a role."""
    ENTITY_TYPE_CHOICES = [
        (0, 'Partyline / Channel'),
        (1, 'Port / Direct'),
    ]

    ACTIVATION_CHOICES = [
        ('talkforcelisten', 'Talk + Force Listen'),
        ('talklisten', 'Talk + Listen'),
        ('talk', 'Talk Only'),
        ('listen', 'Listen Only'),
    ]

    TALK_MODE_CHOICES = [
        ('latching', 'Latching'),
        ('non-latching', 'Non-Latching (Momentary)'),
        ('disabled', 'Disabled'),
    ]

    role = models.ForeignKey(CommConfigRole, on_delete=models.CASCADE, related_name='keysets')
    key_index = models.IntegerField()

    # What this key connects to
    entity_type = models.IntegerField(choices=ENTITY_TYPE_CHOICES, null=True, blank=True)
    partyline = models.ForeignKey(
        CommConfigPartyline, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='keyset_assignments'
    )
    port_reference = models.CharField(max_length=100, blank=True)

    # Key behavior
    activation_state = models.CharField(max_length=20, choices=ACTIVATION_CHOICES, default='talkforcelisten')
    talk_mode = models.CharField(max_length=15, choices=TALK_MODE_CHOICES, default='latching')
    is_call_key = models.BooleanField(default=False)
    is_reply_key = models.BooleanField(default=False)

    # HelixNet-specific
    in_use_tally = models.BooleanField(default=True)
    minimum_volume = models.IntegerField(default=0)
    maximum_volume = models.IntegerField(default=29)
    interlock_group = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Config Keyset"
        verbose_name_plural = "Config Keysets"
        ordering = ['key_index']
        unique_together = ['role', 'key_index']

    def __str__(self):
        key_letter = chr(65 + self.key_index) if self.key_index < 26 else str(self.key_index)
        target = self.partyline.label if self.partyline else self.port_reference or "Unassigned"
        return f"Key {key_letter}: {target}"

    @property
    def key_letter(self):
        if self.role.device_type in ('V12', 'V24', 'V32'):
            return str(self.key_index + 1)
        return chr(65 + self.key_index) if self.key_index < 26 else str(self.key_index)


class CommConfigRoleset(models.Model):
    """Roleset — named position grouping for session assignment."""
    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='rolesets')
    roleset_number = models.IntegerField()
    label = models.CharField(max_length=20)
    addressable = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Config Roleset"
        verbose_name_plural = "Config Rolesets"
        ordering = ['roleset_number']
        unique_together = ['config', 'roleset_number']

    def __str__(self):
        return self.label


class CommConfigSession(models.Model):
    """Session — a device login entry with roleset + default role."""
    SESSION_TYPE_CHOICES = [
        ('B.FSII', 'FreeSpeak II Beltpack'),
        ('B.HBP', 'HelixNet Beltpack'),
        ('B.HKB', 'HelixNet Keypanel'),
        ('S.NEP', 'Station / Arcadia Panel'),
        ('A.CCM', 'Admin (CCM)'),
    ]

    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='sessions')
    session_type = models.CharField(max_length=10, choices=SESSION_TYPE_CHOICES)
    label = models.CharField(max_length=20)
    roleset = models.ForeignKey(
        CommConfigRoleset, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='sessions'
    )
    default_role = models.ForeignKey(
        CommConfigRole, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='default_for_sessions'
    )
    addressable = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Config Session"
        verbose_name_plural = "Config Sessions"
        ordering = ['session_type', 'label']

    def __str__(self):
        return f"{self.label} ({self.get_session_type_display()})"


class CommConfigPortAssignment(models.Model):
    """Assigns a physical/virtual port to a partyline."""
    PORT_TYPE_CHOICES = [
        ('2W', '2-Wire'),
        ('4W', '4-Wire'),
        ('Dante', 'Dante'),
        ('HelixNet', 'HelixNet'),
        ('SA', 'Stage Announce'),
        ('PGM', 'Program'),
    ]

    JOIN_MODE_CHOICES = [
        ('Talk-Listen', 'Talk + Listen'),
        ('Talk', 'Talk Only'),
        ('Listen', 'Listen Only'),
    ]
    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='port_assignments')
    port_type = models.CharField(max_length=10, choices=PORT_TYPE_CHOICES)
    port_label = models.CharField(max_length=30)
    port_gid = models.CharField(max_length=60)
    partyline = models.ForeignKey(
        CommConfigPartyline, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='port_assignments'
    )
    join_mode = models.CharField(max_length=15, choices=JOIN_MODE_CHOICES, default='Talk-Listen')

    # 4-Wire specific
    port_function = models.CharField(
        max_length=10,
        choices=[('4wire-x', '4-Wire-X (To Matrix)'), ('4wire', '4-Wire (To Panel)')],
        default='4wire-x',
        blank=True,
    )
    receive_call_signal = models.BooleanField(default=False)
    output_level = models.CharField(
        max_length=10,
        choices=[('line', 'Line Level (0dB)'), ('mic', 'Mic Level (-55dB)')],
        default='line',
        blank=True,
    )

    # 2-Wire specific
    mode_2w = models.CharField(
        max_length=10,
        choices=[('clearcom', 'Clear-Com'), ('rts', 'RTS')],
        default='clearcom',
        blank=True,
    )
    power_enabled = models.BooleanField(default=False)
    termination_enabled = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Config Port Assignment"
        verbose_name_plural = "Config Port Assignments"
        ordering = ['port_type', 'port_label']

    def __str__(self):
        pl = self.partyline.label if self.partyline else 'Unassigned'
        return f"{self.port_label} → {pl} ({self.join_mode})"


class CommConfigDanteChannel(models.Model):
    """A Dante audio channel assigned to a partyline."""
    DIRECTION_CHOICES = [
        ('send', 'Send (Output)'),
        ('receive', 'Receive (Input)'),
    ]

    config = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='dante_channels')
    channel_number = models.IntegerField()
    label = models.CharField(max_length=40)
    direction = models.CharField(max_length=10, choices=DIRECTION_CHOICES, default='receive')
    partyline = models.ForeignKey(
        CommConfigPartyline, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='dante_channels'
    )

    class Meta:
        verbose_name = "Dante Channel"
        verbose_name_plural = "Dante Channels"
        ordering = ['direction', 'channel_number']
        unique_together = ['config', 'direction', 'channel_number']

    def __str__(self):
        pl = self.partyline.label if self.partyline else 'Unassigned'
        return f"Dante {self.direction} {self.channel_number}: {self.label} → {pl}"
        return f"{self.config} / {self.get_interface_display()}"


class CommConfigNetworkPort(models.Model):
    """One row per physical LAN port (1-4) on the Arcadia."""
    TRAFFIC_TYPE_CHOICES = [
        ('disabled', 'Disabled'),
        ('admin',    'Management'),
        ('aes67',    'AES67'),
        ('dante',    'Dante'),
    ]
    DANTE_REDUNDANCY_CHOICES = [
        ('primary',   'Primary'),
        ('secondary', 'Secondary'),
    ]
    MODE_CHOICES = [
        ('dhcp',   'DHCP (Dynamic)'),
        ('static', 'Static'),
    ]

    config       = models.ForeignKey(CommConfig, on_delete=models.CASCADE, related_name='network_ports')
    port_number  = models.IntegerField()  # 1-4
    traffic_type = models.CharField(max_length=20, choices=TRAFFIC_TYPE_CHOICES, default='disabled')
    mode         = models.CharField(max_length=10, choices=MODE_CHOICES, default='dhcp')
    static_ip    = models.CharField(max_length=15, blank=True, default='')
    netmask      = models.CharField(max_length=15, blank=True, default='')
    gateway      = models.CharField(max_length=15, blank=True, default='')
    dns1         = models.CharField(max_length=15, blank=True, default='')
    dns2         = models.CharField(max_length=15, blank=True, default='')
    ptp_follower_mode = models.BooleanField(default=False)
    dante_redundancy = models.CharField(max_length=10, choices=[('primary','Primary'),('secondary','Secondary')], default='primary')

    class Meta:
        verbose_name = "Network Port"
        verbose_name_plural = "Network Ports"
        ordering = ['port_number']
        unique_together = [['config', 'port_number']]

    def __str__(self):
        return f"{self.config} / Port {self.port_number} ({self.get_traffic_type_display()})"






# ==============================================================================
# DANTE SUBSCRIPTION PLANNER MODELS
# Append these to the bottom of planner/models.py
# ==============================================================================

# ── Shared constants ──────────────────────────────────────────────────────────

DANTE_SAMPLE_RATE_CHOICES = [
    (44100, '44.1 kHz'),
    (48000, '48 kHz'),
    (88200, '88.2 kHz'),
    (96000, '96 kHz'),
]

DANTE_ENCODING_CHOICES = [
    (16, '16-bit'),
    (24, '24-bit'),
    (32, '32-bit'),
]


# ── Thin OneToOne extensions on existing models ───────────────────────────────

class DanteConsoleConfig(models.Model):
    """
    Adds Dante-specific fields to an existing Console record.
    OneToOne so we never duplicate the device list.
    """
    console = models.OneToOneField(
        'Console',
        on_delete=models.CASCADE,
        related_name='dante_config',
    )

    # Identity on the Dante network
    dante_name = models.CharField(
        max_length=100,
        help_text="Dante network device name — must match exactly (case-sensitive).",
    )

    # Audio format
    sample_rate = models.IntegerField(
        choices=DANTE_SAMPLE_RATE_CHOICES,
        default=48000,
        verbose_name="Sample Rate",
    )
    encoding = models.IntegerField(
        choices=DANTE_ENCODING_CHOICES,
        default=24,
        verbose_name="Bit Depth",
    )

    # Channel counts — drives label list length & grid dimensions
    tx_channel_count = models.PositiveIntegerField(
        default=0,
        verbose_name="TX Channel Count",
        help_text="Number of Dante send (TX) channels this device advertises.",
    )
    rx_channel_count = models.PositiveIntegerField(
        default=0,
        verbose_name="RX Channel Count",
        help_text="Number of Dante receive (RX) channels this device has.",
    )

    # Per-channel labels — list of strings, index 0 = channel 1
    # Empty string in the list means "use the auto-generated default"
    tx_channel_labels = models.JSONField(
        default=list,
        blank=True,
        verbose_name="TX Channel Labels",
        help_text='JSON list of TX channel names. e.g. ["Main L", "Main R", ""]',
    )
    rx_channel_labels = models.JSONField(
        default=list,
        blank=True,
        verbose_name="RX Channel Labels",
        help_text='JSON list of RX channel names.',
    )

    # Clock / sync
    is_clock_master = models.BooleanField(
        default=False,
        verbose_name="Clock Master",
        help_text="Designate this device as the Dante clock master.",
    )
    clock_subdomain = models.CharField(
        max_length=50,
        blank=True,
        default='',
        verbose_name="Clock Subdomain",
        help_text="Dante clock subdomain (leave blank for default subdomain).",
    )

    class Meta:
        verbose_name = "Dante Console Config"
        verbose_name_plural = "Dante Console Configs"

    def __str__(self):
        return f"Dante: {self.dante_name} ({self.console.name})"

    # ── Label helpers ──────────────────────────────────────────────────────────

    def get_tx_label(self, channel_number: int) -> str:
        """
        Return the TX label for a 1-indexed channel.
        Falls back to '<dante_name> NN' if the slot is empty or missing.
        """
        idx = channel_number - 1
        labels = self.tx_channel_labels or []
        if 0 <= idx < len(labels) and labels[idx]:
            return labels[idx]
        return f"{self.dante_name} {channel_number:02d}"

    def get_rx_label(self, channel_number: int) -> str:
        """Return the RX label for a 1-indexed channel."""
        idx = channel_number - 1
        labels = self.rx_channel_labels or []
        if 0 <= idx < len(labels) and labels[idx]:
            return labels[idx]
        return f"{self.dante_name} {channel_number:02d}"

    def tx_labels_full(self) -> list[str]:
        """Resolved label list (length == tx_channel_count), no blanks."""
        return [self.get_tx_label(i + 1) for i in range(self.tx_channel_count)]

    def rx_labels_full(self) -> list[str]:
        """Resolved label list (length == rx_channel_count), no blanks."""
        return [self.get_rx_label(i + 1) for i in range(self.rx_channel_count)]


class DanteDeviceConfig(models.Model):
    """
    Adds Dante-specific fields to an existing Device (I/O Device) record.
    Mirrors DanteConsoleConfig exactly so views can treat both uniformly.
    """
    device = models.OneToOneField(
        'Device',
        on_delete=models.CASCADE,
        related_name='dante_config',
    )

    dante_name = models.CharField(
        max_length=100,
        help_text="Dante network device name — must match exactly (case-sensitive).",
    )
    sample_rate = models.IntegerField(
        choices=DANTE_SAMPLE_RATE_CHOICES,
        default=48000,
        verbose_name="Sample Rate",
    )
    encoding = models.IntegerField(
        choices=DANTE_ENCODING_CHOICES,
        default=24,
        verbose_name="Bit Depth",
    )
    tx_channel_count = models.PositiveIntegerField(
        default=0,
        verbose_name="TX Channel Count",
    )
    rx_channel_count = models.PositiveIntegerField(
        default=0,
        verbose_name="RX Channel Count",
    )
    tx_channel_labels = models.JSONField(default=list, blank=True, verbose_name="TX Channel Labels")
    rx_channel_labels = models.JSONField(default=list, blank=True, verbose_name="RX Channel Labels")
    is_clock_master = models.BooleanField(default=False, verbose_name="Clock Master")
    clock_subdomain = models.CharField(max_length=50, blank=True, default='', verbose_name="Clock Subdomain")

    class Meta:
        verbose_name = "Dante Device Config"
        verbose_name_plural = "Dante Device Configs"

    def __str__(self):
        return f"Dante: {self.dante_name} ({self.device.name})"

    def get_tx_label(self, channel_number: int) -> str:
        idx = channel_number - 1
        labels = self.tx_channel_labels or []
        if 0 <= idx < len(labels) and labels[idx]:
            return labels[idx]
        return f"{self.dante_name} {channel_number:02d}"

    def get_rx_label(self, channel_number: int) -> str:
        idx = channel_number - 1
        labels = self.rx_channel_labels or []
        if 0 <= idx < len(labels) and labels[idx]:
            return labels[idx]
        return f"{self.dante_name} {channel_number:02d}"

    def tx_labels_full(self) -> list[str]:
        return [self.get_tx_label(i + 1) for i in range(self.tx_channel_count)]

    def rx_labels_full(self) -> list[str]:
        return [self.get_rx_label(i + 1) for i in range(self.rx_channel_count)]


# ── Subscription model ────────────────────────────────────────────────────────

class DanteSubscription(models.Model):
    """
    One row = one Dante subscription (one RX channel subscribed to one TX channel).

    Both the RX side and TX side can be either a Console or a Device.
    Exactly one of {rx_console, rx_device} must be non-null.
    Exactly one of {tx_console, tx_device} must be non-null.

    Channel numbers are 1-indexed to match Dante Controller's danteId attribute.
    Channel names are stored denormalised for fast XML export — they shadow the
    labels stored on DanteConsoleConfig / DanteDeviceConfig, but can be
    individually overridden here without touching the config.

    XML export shape (receiver side, per Dante Controller preset v3.0.0):
        <rxchannel danteId="{rx_channel}" mediaType="audio">
            <n>{rx_channel_name}</n>
            <subscribed_channel>{tx_channel_name}</subscribed_channel>
            <subscribed_device>{tx_dante_name}</subscribed_device>
        </rxchannel>
    """

    project = models.ForeignKey(
        'Project',
        on_delete=models.CASCADE,
        related_name='dante_subscriptions',
    )

    # ── RX side ────────────────────────────────────────────────────────────────
    rx_console = models.ForeignKey(
        'Console',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='dante_rx_subscriptions',
        verbose_name="RX Console",
    )
    rx_device = models.ForeignKey(
        'Device',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='dante_rx_subscriptions',
        verbose_name="RX Device",
    )
    rx_channel = models.PositiveIntegerField(verbose_name="RX Channel #")
    rx_channel_name = models.CharField(
        max_length=100,
        verbose_name="RX Channel Name",
        help_text="Name as it appears on the RX device's Dante channel.",
    )

    # ── TX side ────────────────────────────────────────────────────────────────
    tx_console = models.ForeignKey(
        'Console',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='dante_tx_subscriptions',
        verbose_name="TX Console",
    )
    tx_device = models.ForeignKey(
        'Device',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='dante_tx_subscriptions',
        verbose_name="TX Device",
    )
    tx_channel = models.PositiveIntegerField(verbose_name="TX Channel #")
    tx_channel_name = models.CharField(
        max_length=100,
        verbose_name="TX Channel Name",
        help_text="TX channel name that will appear in subscribed_channel tag.",
    )

    # ── Optional note ──────────────────────────────────────────────────────────
    notes = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        verbose_name = "Dante Subscription"
        verbose_name_plural = "Dante Subscriptions"
        # Uniqueness: each RX channel can only be subscribed to one source
        # We use a DB constraint via clean() rather than unique_together because
        # the RX device is expressed as two nullable FK columns.
        ordering = ['rx_console', 'rx_device', 'rx_channel']

    def __str__(self):
        return (
            f"{self.rx_dante_name} RX{self.rx_channel} ← "
            f"{self.tx_dante_name} TX{self.tx_channel}"
        )

    # ── Convenience properties ─────────────────────────────────────────────────

    @property
    def rx_dante_name(self) -> str:
        """The Dante device name of the receiving side."""
        if self.rx_console_id:
            try:
                return self.rx_console.dante_config.dante_name
            except DanteConsoleConfig.DoesNotExist:
                return self.rx_console.name
        if self.rx_device_id:
            try:
                return self.rx_device.dante_config.dante_name
            except DanteDeviceConfig.DoesNotExist:
                return self.rx_device.name
        return "Unknown"

    @property
    def tx_dante_name(self) -> str:
        """The Dante device name of the transmitting side."""
        if self.tx_console_id:
            try:
                return self.tx_console.dante_config.dante_name
            except DanteConsoleConfig.DoesNotExist:
                return self.tx_console.name
        if self.tx_device_id:
            try:
                return self.tx_device.dante_config.dante_name
            except DanteDeviceConfig.DoesNotExist:
                return self.tx_device.name
        return "Unknown"

    @property
    def rx_entity(self):
        """Return the Console or Device on the RX side."""
        return self.rx_console if self.rx_console_id else self.rx_device

    @property
    def tx_entity(self):
        """Return the Console or Device on the TX side."""
        return self.tx_console if self.tx_console_id else self.tx_device

    @property
    def rx_entity_type(self) -> str:
        """'console' or 'device'"""
        return 'console' if self.rx_console_id else 'device'

    @property
    def tx_entity_type(self) -> str:
        return 'console' if self.tx_console_id else 'device'

    # ── Validation ─────────────────────────────────────────────────────────────

    def clean(self):
        from django.core.exceptions import ValidationError

        # Exactly one RX source
        rx_set = bool(self.rx_console_id) + bool(self.rx_device_id)
        if rx_set != 1:
            raise ValidationError(
                "A subscription must have exactly one RX device: "
                "set either rx_console OR rx_device, not both (or neither)."
            )

        # Exactly one TX source
        tx_set = bool(self.tx_console_id) + bool(self.tx_device_id)
        if tx_set != 1:
            raise ValidationError(
                "A subscription must have exactly one TX device: "
                "set either tx_console OR tx_device, not both (or neither)."
            )

        # RX and TX must not be the same device
        rx_id = (self.rx_entity_type, self.rx_console_id or self.rx_device_id)
        tx_id = (self.tx_entity_type, self.tx_console_id or self.tx_device_id)
        if rx_id == tx_id:
            raise ValidationError("RX and TX device cannot be the same.")

        # Channel numbers must be ≥ 1
        if self.rx_channel < 1:
            raise ValidationError("RX channel number must be ≥ 1.")
        if self.tx_channel < 1:
            raise ValidationError("TX channel number must be ≥ 1.")

        # Duplicate RX channel check: a given RX channel on a given device
        # can only appear once (one sub per input slot).
        qs = DanteSubscription.objects.filter(
            project=self.project,
            rx_console=self.rx_console,
            rx_device=self.rx_device,
            rx_channel=self.rx_channel,
        ).exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError(
                f"RX channel {self.rx_channel} on this device already has a subscription."
            )


# --- Network Health Monitor Models ---

class MonitorSession(models.Model):
    project = models.ForeignKey('Project', on_delete=models.CASCADE,
                                related_name='monitor_sessions')
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    show_mode = models.CharField(
        max_length=10,
        choices=[('setup', 'Setup'), ('show', 'Show'), ('wrap', 'Wrap')],
        default='show',
    )

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"Session {self.pk} — {self.project} ({self.started_at:%Y-%m-%d %H:%M})"


class DiscoveredDevice(models.Model):
    DOMAIN_CHOICES = [
        ('la_network', 'LA Network'),
        ('dante', 'Dante'),
        ('switch', 'Switch'),
        ('unknown', 'Unknown'),
    ]
    STATE_CHOICES = [
        ('online', 'Online'),
        ('offline', 'Offline'),
        ('unknown', 'Unknown'),
    ]
    CLOCK_ROLE_CHOICES = [
        ('master', 'Master'),
        ('locked', 'Locked'),
        ('unlocked', 'Unlocked'),
        ('unknown', 'Unknown'),
    ]
    project = models.ForeignKey('Project', on_delete=models.CASCADE,
                                related_name='discovered_devices')
    label = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField()
    domain = models.CharField(max_length=20, choices=DOMAIN_CHOICES, default='unknown')
    is_active = models.BooleanField(default=True)
    consecutive_failures = models.PositiveIntegerField(default=0)
    last_known_state = models.CharField(max_length=10, choices=STATE_CHOICES, default='unknown')
    last_seen = models.DateTimeField(null=True, blank=True)
    discovered_at = models.DateTimeField(auto_now_add=True)

    # Phase 3: Dante-specific fields
    dante_device_name = models.CharField(max_length=200, blank=True,
        help_text="Device name from Dante mDNS discovery (may differ from label)")
    clock_role = models.CharField(max_length=20, choices=CLOCK_ROLE_CHOICES, default='unknown',
        help_text="PTP clock role: master, locked, unlocked, or unknown (advisory)")
    tx_channel_count = models.PositiveIntegerField(null=True, blank=True,
        help_text="Dante transmit channel count from protocol query")
    rx_channel_count = models.PositiveIntegerField(null=True, blank=True,
        help_text="Dante receive channel count from protocol query")
    dante_model_id = models.CharField(max_length=50, blank=True,
        help_text="Dante hardware model identifier from mDNS")
    dante_mac_address = models.CharField(max_length=20, blank=True,
        help_text="Dante interface MAC address from mDNS")

    class Meta:
        unique_together = [('project', 'ip_address')]
        ordering = ['domain', 'label', 'ip_address']

    def __str__(self):
        return f"{self.label or self.ip_address} ({self.domain})"

    def status(self):
        # Never-seen devices show as unreachable (grey), not offline (red)
        if self.last_seen is None and self.last_known_state != 'online':
            return 'unreachable'
        if self.last_known_state == 'online':
            return 'online'
        if 0 < self.consecutive_failures < 3:
            return 'flapping'
        if self.consecutive_failures >= 3:
            return 'offline'
        return 'unknown'

    def as_status_dict(self):
        d = {
            'device_id': self.pk,
            'label': self.label or self.ip_address,
            'ip': self.ip_address,
            'domain': self.domain,
            'status': self.status(),
            'consecutive_failures': self.consecutive_failures,
            'last_seen': self.last_seen.isoformat() if self.last_seen else None,
        }
        if self.domain == 'dante':
            d.update({
                'dante_device_name': self.dante_device_name,
                'clock_role': self.clock_role,
                'tx_channels': self.tx_channel_count,
                'rx_channels': self.rx_channel_count,
            })
        return d


class PollResult(models.Model):
    device = models.ForeignKey(DiscoveredDevice, on_delete=models.CASCADE,
                               related_name='poll_results')
    session = models.ForeignKey(MonitorSession, on_delete=models.CASCADE,
                                related_name='poll_results')
    polled_at = models.DateTimeField(auto_now_add=True)
    is_reachable = models.BooleanField()
    latency_ms = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['device', 'polled_at']),
            models.Index(fields=['session', 'polled_at']),
        ]

    def __str__(self):
        state = 'up' if self.is_reachable else 'down'
        return f"{self.device} {state} @ {self.polled_at:%H:%M:%S}"


class DeviceEvent(models.Model):
    EVENT_CHOICES = [
        ('ONLINE', 'Came online'),
        ('OFFLINE', 'Went offline'),
        ('SCAN_STARTED', 'Network scan started'),
        ('MONITOR_STARTED', 'Monitor started'),
        ('PORT_DOWN', 'Switch port went down'),
        ('PORT_UP', 'Switch port came up'),
        ('BW_WARNING', 'Bandwidth threshold exceeded'),
        ('BW_CRITICAL', 'Bandwidth critical threshold exceeded'),
        ('DANTE_DISCOVERED', 'Dante device discovered'),
        ('DANTE_LOST', 'Dante device lost'),
    ]
    device = models.ForeignKey(DiscoveredDevice, on_delete=models.CASCADE,
                               related_name='events', null=True, blank=True)
    session = models.ForeignKey(MonitorSession, on_delete=models.CASCADE,
                                related_name='events')
    occurred_at = models.DateTimeField(auto_now_add=True)
    event_type = models.CharField(max_length=30, choices=EVENT_CHOICES)
    details = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=['session', 'occurred_at'])]
        ordering = ['-occurred_at']

    def as_sse_dict(self):
        return {
            'id': self.pk,
            'type': self.event_type,
            'device_id': self.device_id,
            'device_name': self.device.label if self.device else None,
            'occurred_at': self.occurred_at.isoformat(),
            'details': self.details,
        }


# -- Phase 2 models ---------------------------------------------------------

class ProjectSNMPConfig(models.Model):
    """Per-project SNMP v2c community string (per D-02). One row per project."""
    project = models.OneToOneField(
        'Project', on_delete=models.CASCADE,
        related_name='snmp_config',
    )
    community_string = models.CharField(
        max_length=255, default='public',
        help_text="SNMP v2c community string for all switches in this project.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"SNMP config for {self.project}"


class SwitchPortSnapshot(models.Model):
    """Latest port-level SNMP data per poll cycle.
    update_or_create(device, session, port_index) — one row per port, replaced each cycle."""
    device = models.ForeignKey(
        'DiscoveredDevice', on_delete=models.CASCADE,
        related_name='port_snapshots',
    )
    session = models.ForeignKey(
        'MonitorSession', on_delete=models.CASCADE,
        related_name='port_snapshots',
    )
    port_index = models.PositiveIntegerField()
    port_description = models.CharField(max_length=100, blank=True)
    oper_status = models.CharField(
        max_length=10,
        choices=[('up', 'Up'), ('down', 'Down'), ('unknown', 'Unknown')],
        default='unknown',
    )
    speed_mbps = models.PositiveIntegerField(null=True, blank=True)
    bandwidth_pct = models.FloatField(null=True, blank=True)
    error_count = models.PositiveBigIntegerField(default=0)
    polled_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('device', 'session', 'port_index')]
        indexes = [
            models.Index(fields=['device', 'session']),
        ]

    def __str__(self):
        return f"{self.device} port {self.port_index} ({self.oper_status})"

# ======== Mic Plan ========
#
# A run-of-show PDF ("showflow") imported per ShowDay, parsed in the request
# and never stored: only the rows and what was read from them are kept. A day
# may come in several parts (an AM and a PM file); people belong to the day,
# so a merge or a Presenter link made on one part holds across all of them
# and survives re-importing either. Nothing here writes to Mic Tracker.

class ShowflowImport(models.Model):
    STATUS_CHOICES = [('pending', 'Pending'), ('active', 'Active')]

    day = models.ForeignKey(ShowDay, on_delete=models.CASCADE, related_name='showflow_imports')
    # 'pending' between upload and the replace-or-add choice; never shown.
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active')
    part_order = models.PositiveSmallIntegerField(default=0)
    source_filename = models.CharField(max_length=255)
    imported_at = models.DateTimeField(auto_now_add=True)
    imported_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    page_count = models.PositiveSmallIntegerField(default=0)
    detected_columns = models.JSONField(default=list, blank=True)
    crew_names = models.JSONField(default=list, blank=True)
    # Segment breaks set by hand, by the heading's line (kept on Replace):
    # {line: {is_break, by, by_name, at}}. Absent: the detected value.
    break_overrides = models.JSONField(default=dict, blank=True)
    # Parse warnings and review flags: [{kind, text, row_order, person}].
    warnings = models.JSONField(default=list, blank=True)
    # What the user said about single rows (planner.mic_plan.overrides), each
    # following its row by rowkey; kept on Replace like break_overrides.
    row_overrides = models.JSONField(default=list, blank=True)
    # Segment span in minutes from midnight; decides replace-or-add.
    span_start = models.PositiveSmallIntegerField(null=True, blank=True)
    span_end = models.PositiveSmallIntegerField(null=True, blank=True)
    # SHA-256 of the uploaded PDF: the walkthrough checks that the file picked
    # on a device is this one. A hash, not the file (showflows are under NDA).
    # Blank on imports from before it was kept.
    file_sha256 = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        verbose_name = 'Showflow import'
        verbose_name_plural = 'Mic Plan'
        ordering = ['day', 'part_order', 'id']

    def __str__(self):
        return f'{self.day} — {self.source_filename}'


class ShowflowRow(models.Model):
    showflow_import = models.ForeignKey(ShowflowImport, on_delete=models.CASCADE,
                                        related_name='rows')
    order = models.PositiveIntegerField()
    page_no = models.PositiveSmallIntegerField(default=1)
    line_no = models.CharField(max_length=20, blank=True)
    start_text = models.CharField(max_length=50, blank=True)
    end_text = models.CharField(max_length=50, blank=True)
    duration_text = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    speaker_text = models.TextField(blank=True)
    bsm_text = models.TextField(blank=True)
    audio_text = models.TextField(blank=True)
    notes_text = models.TextField(blank=True)
    is_segment = models.BooleanField(default=False)
    segment_t0 = models.PositiveSmallIntegerField(null=True, blank=True)
    segment_t1 = models.PositiveSmallIntegerField(null=True, blank=True)
    est_time = models.PositiveSmallIntegerField(null=True, blank=True)
    # The row's own Start time, not interpolated between its neighbours.
    time_exact = models.BooleanField(default=False)
    # Where the row is on page ``page_no``: [x0, top, x1, bottom] as fractions
    # of the page as shown (extract._box). None on imports from before it
    # was kept; Re-read can't add it (no PDF), only a new import.
    bbox = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ['showflow_import', 'order']
        constraints = [
            UniqueConstraint(fields=['showflow_import', 'order'], name='uniq_showflow_row_order'),
        ]

    def __str__(self):
        return f'{self.line_no or self.order}: {self.description[:40]}'

    @property
    def is_blank(self):
        return not any((self.start_text, self.description, self.speaker_text, self.bsm_text,
                        self.notes_text))

    def as_parser_row(self):
        return {'line': self.line_no, 'start': self.start_text, 'end': self.end_text,
                'duration': self.duration_text, 'description': self.description,
                'speaker': self.speaker_text, 'bsm': self.bsm_text, 'audio': self.audio_text,
                'notes': self.notes_text}


class ShowflowPerson(models.Model):
    MIC_HINT_CHOICES = [('', '—'), ('HH', 'Handheld'), ('backup', 'Backup mic')]

    day = models.ForeignKey(ShowDay, on_delete=models.CASCADE, related_name='showflow_people')
    display_name = models.CharField(max_length=200)
    # Lower-cased, spaces collapsed: what a re-import matches on.
    name_key = models.CharField(max_length=200)
    # Other spellings merged into this person on the review page.
    aliases = models.JSONField(default=list, blank=True)
    presenter = models.ForeignKey(Presenter, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='showflow_people')
    mic_hint = models.CharField(max_length=10, choices=MIC_HINT_CHOICES, blank=True, default='')
    # Set once someone picks a hint by hand; a re-parse then leaves it alone.
    mic_hint_locked = models.BooleanField(default=False)
    BACKUP_TYPE_CHOICES = [('HH', 'Handheld'), ('body', 'Body pack')]
    # With mic_hint 'backup', the extra pack the plan reserves for them.
    backup_mic_type = models.CharField(max_length=4, choices=BACKUP_TYPE_CHOICES, default='HH')
    # {'bsm_only': bool, 'rows': {import id: [row order, ...]},
    #  'spans': {import id: [[row order, column, start, end], ...]}} -- column is the
    #  parser's ('speaker', 'description' or 'bsm'); the characters the name came from.
    flags = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['day', 'display_name']
        constraints = [
            UniqueConstraint(fields=['day', 'name_key'], name='uniq_showflow_person_day_name'),
        ]

    def __str__(self):
        return self.display_name


class ShowflowEvent(models.Model):
    KIND_CHOICES = [('send', 'Send'), ('catch', 'Catch')]

    row = models.ForeignKey(ShowflowRow, on_delete=models.CASCADE, related_name='events')
    person = models.ForeignKey(ShowflowPerson, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    # When it happens, minutes from midnight (see parser.event_minute).
    event_min = models.PositiveSmallIntegerField(null=True, blank=True)
    # Orders of every row of the part the cue's words came from: ``row``'s
    # alone, or more when the cue spills onto the next row or page.
    source_rows = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['row__showflow_import', 'row__order', 'id']

    def __str__(self):
        return f'{self.kind} {self.person} @ {self.row}'


class MicPlanSettings(models.Model):
    project = models.OneToOneField(Project, on_delete=models.CASCADE,
                                   related_name='mic_plan_settings')
    a2_count = models.PositiveSmallIntegerField(
        'A2s', default=1, validators=[MinValueValidator(1), MaxValueValidator(10)])
    mic_min = models.PositiveSmallIntegerField(
        'Mic (min)', default=3, validators=[MinValueValidator(1), MaxValueValidator(30)])
    demic_min = models.PositiveSmallIntegerField(
        'De-mic (min)', default=3, validators=[MinValueValidator(1), MaxValueValidator(30)])
    premic_lead_min = models.PositiveSmallIntegerField(
        'Pre-mic lead (min)', default=30, validators=[MinValueValidator(0), MaxValueValidator(240)])
    margin_min = models.PositiveSmallIntegerField(
        'Margin (min)', default=5, validators=[MinValueValidator(0), MaxValueValidator(60)])
    # The wireless rig, numbered 1..wireless_channels as patched on the
    # console: body packs first, the last handheld_channels are handhelds,
    # and the last spare_handhelds of those are kept unassigned. Blank
    # channels: no rig, the plan reports the packs it needs (body from 1,
    # handhelds after the last body pack, spares after them).
    wireless_channels = models.PositiveSmallIntegerField(
        'Wireless channels', null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(200)])
    handheld_channels = models.PositiveSmallIntegerField(
        'Handhelds (last N channels)', default=0, validators=[MaxValueValidator(200)])
    spare_handhelds = models.PositiveSmallIntegerField(
        'Spare handhelds (kept unassigned at the end)', default=0, validators=[MaxValueValidator(200)])
    PACK_POLICY_CHOICES = [('recycle_at_breaks', 'Recycle at breaks'), ('fewest_packs', 'Fewest packs')]
    # recycle_at_breaks: a worn pack goes to someone else only after a break.
    pack_policy = models.CharField('Pack use', max_length=20, choices=PACK_POLICY_CHOICES,
                                   default='recycle_at_breaks')
    SHOWFLOW_NUMBERS_CHOICES = [('compare', 'Compare in Review'), ('follow', 'Follow them (pin from the start)')]
    # Mic numbers the showflow calls out. compare: plan as usual and list the
    # differences in Review. follow: each is a pin from the start.
    showflow_numbers = models.CharField('Showflow mic numbers', max_length=10, choices=SHOWFLOW_NUMBERS_CHOICES,
                                        default='compare')

    class Meta:
        verbose_name = 'Mic Plan settings'
        verbose_name_plural = 'Mic Plan settings'

    def __str__(self):
        return f'Mic Planner settings — {self.project}'


class MicPlan(models.Model):
    """The draft mic plan of a show day (planner.mic_plan.solver), as last
    generated. Its A2 actions are the only source for the page, plan.json and
    the A2 schedule: nothing re-solves to display them. Nothing here writes
    to Mic Tracker."""
    CUE_MODE_CHOICES = [('cues', 'Cues'), ('line estimates', 'Line estimates')]

    day = models.OneToOneField(ShowDay, on_delete=models.CASCADE, related_name='mic_plan')
    generated_at = models.DateTimeField()
    generated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    # +1 on every generate, edit and undo.
    version = models.PositiveIntegerField(default=0)
    settings = models.JSONField(default=dict, blank=True)     # MicPlanSettings at generation
    cue_mode = models.CharField(max_length=20, choices=CUE_MODE_CHOICES, default='cues')
    # Set when the day's imports, people or mic hints change after generation.
    stale = models.BooleanField(default=False)
    # [{row, part, name, t0, t1, is_break, busy: [min per A2]}], as the plan saw them.
    segments = models.JSONField(default=list, blank=True)
    # The plan's own flags: [{kind, text, row, person}].
    flags = models.JSONField(default=list, blank=True)
    # [{rf, pool, label, host, backup_of, spare}], RF order.
    packs = models.JSONField(default=list, blank=True)
    swaps = models.PositiveIntegerField(default=0)
    # Packs each policy needs for this day at the plan's other settings, pack
    # counts blank: {policy: {body, hh, mid_session}}.
    policy_counts = models.JSONField(default=dict, blank=True)
    # What the latest generate, edit or undo changed against the version
    # before it: [{key, name, line, from, to, from_pool, to_pool, pinned}].
    changes = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name = 'Mic plan'

    def __str__(self):
        return f'Mic plan — {self.day} v{self.version}'


class MicPlanAppearance(models.Model):
    """Someone on stage from on_min to off_min. Rows and people are snapshot
    by label/name too, so a plan stays readable after a re-import."""
    SOURCE_CHOICES = [('cue', 'Send/catch'), ('listed', 'Listed'), ('host', 'Host')]
    MIC_TYPE_CHOICES = [('body', 'Body pack'), ('HH', 'Handheld')]

    plan = models.ForeignKey(MicPlan, on_delete=models.CASCADE, related_name='appearances')
    key = models.PositiveIntegerField()                  # the solver's index, for references
    person = models.ForeignKey(ShowflowPerson, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='+')
    person_name = models.CharField(max_length=200)
    part = models.ForeignKey(ShowflowImport, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+')
    on_min = models.FloatField()
    off_min = models.FloatField()
    on_row = models.ForeignKey(ShowflowRow, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='+')
    off_row = models.ForeignKey(ShowflowRow, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    on_line = models.CharField(max_length=20, blank=True)
    off_line = models.CharField(max_length=20, blank=True)
    mic_type = models.CharField(max_length=4, choices=MIC_TYPE_CHOICES, default='body')
    source = models.CharField(max_length=6, choices=SOURCE_CHOICES, default='cue')
    is_host = models.BooleanField(default=False)
    # What the plan assumed, in words, and the row it is about.
    assumed = models.CharField(max_length=200, blank=True)
    note_row = models.ForeignKey(ShowflowRow, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='+')
    # solver.Appearance.skey: what edits are keyed on (survives re-solves
    # and re-imports, unlike ``key``).
    skey = models.CharField(max_length=300, blank=True)
    # A host's times on stage, [[on, off], ...] (the appearance itself spans
    # the day). Empty for everyone else, and for hosts in plans from before PR 5.
    stage = models.JSONField(default=list, blank=True)
    # From the edit log: the RF and/or body/HH type the A2 pinned it to.
    pinned_rf = models.PositiveSmallIntegerField(null=True, blank=True)
    pinned_type = models.CharField(max_length=4, choices=MIC_TYPE_CHOICES, blank=True)

    class Meta:
        ordering = ['plan', 'on_min', 'key']
        constraints = [
            UniqueConstraint(fields=['plan', 'key'], name='uniq_mic_plan_appearance_key'),
        ]

    def __str__(self):
        return f'{self.person_name} {self.on_line}–{self.off_line}'


class MicPlanAssignment(models.Model):
    HOW_CHOICES = [('same as before', 'Same as before'), ('recycled', 'Recycled'), ('new', 'New'),
                   ('host', 'Host'), ('backup', 'Backup'), ('pinned', 'Pinned')]

    appearance = models.ForeignKey(MicPlanAppearance, on_delete=models.CASCADE,
                                   related_name='assignments')
    rf_number = models.PositiveSmallIntegerField()
    how = models.CharField(max_length=20, choices=HOW_CHOICES)
    backup = models.BooleanField(default=False)          # their backup pack, not their main one

    class Meta:
        ordering = ['appearance', 'backup']
        constraints = [
            UniqueConstraint(fields=['appearance', 'backup'], name='uniq_mic_plan_assignment'),
        ]

    def __str__(self):
        return f'RF{self.rf_number} {self.appearance}'


class MicPlanEdit(models.Model):
    """One change the A2 made to a day's plan, in order. Replayed (by
    appearance key) on every re-solve; an edit whose key no longer matches
    is kept and reported, not applied. Undo deletes the last one."""
    KIND_CHOICES = [('move_rf', 'Move to RF'), ('set_mic_type', 'Switch body/HH'), ('unpin', 'Unpin')]

    plan = models.ForeignKey(MicPlan, on_delete=models.CASCADE, related_name='edits')
    seq = models.PositiveIntegerField()
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    key = models.CharField(max_length=300)               # MicPlanAppearance.skey
    # move_rf: {rf, pool}; set_mic_type: {mic_type}; all: {name, line, from_rf, from_pool}
    # as it was when made, for Undo and Review.
    value = models.JSONField(default=dict, blank=True)
    # The plan's RFs just before: {skey: [rf, pool]}. Undo re-solves preferring these.
    before = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['plan', 'seq']
        constraints = [
            UniqueConstraint(fields=['plan', 'seq'], name='uniq_mic_plan_edit_seq'),
        ]

    def __str__(self):
        return f'{self.plan} edit {self.seq} {self.kind} {self.key}'


class MicPlanA2Action(models.Model):
    """One mic or de-mic by one A2 (or, a2_index 0, a de-mic helper's: see
    solver.is_helper): the single source for the Showflow + plan
    "A2 does here" column, plan.json and the A2 schedule / PDF (PR 4).
    Formatted only by planner.mic_plan.display.format_action."""
    KIND_CHOICES = [('mic', 'Mic'), ('demic', 'De-mic')]

    plan = models.ForeignKey(MicPlan, on_delete=models.CASCADE, related_name='actions')
    a2_index = models.PositiveSmallIntegerField(default=1)
    seq = models.PositiveIntegerField()                  # order within that A2's day
    kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    start_min = models.FloatField()
    end_min = models.FloatField()
    appearance = models.ForeignKey(MicPlanAppearance, on_delete=models.CASCADE,
                                   related_name='actions')
    person = models.ForeignKey(ShowflowPerson, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='+')
    person_name = models.CharField(max_length=200)
    rf_number = models.PositiveSmallIntegerField()
    # The showflow line it sits on, and the segment that line is in.
    row = models.ForeignKey(ShowflowRow, on_delete=models.SET_NULL, null=True, blank=True,
                            related_name='+')
    line = models.CharField(max_length=20, blank=True)
    segment = models.ForeignKey(ShowflowRow, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    reason = models.CharField(max_length=40)
    late = models.BooleanField(default=False)
    tight = models.BooleanField(default=False)
    wait_min = models.PositiveIntegerField(default=0)
    backup = models.BooleanField(default=False)

    class Meta:
        ordering = ['plan', 'start_min', 'a2_index', 'seq']
        constraints = [
            UniqueConstraint(fields=['plan', 'a2_index', 'seq'], name='uniq_mic_plan_action_seq'),
        ]

    def __str__(self):
        from planner.mic_plan.solver import is_helper
        who = 'Helper' if is_helper(self) else f'A2 {self.a2_index}'
        return f'{who} #{self.seq} {self.kind} {self.person_name}'


class MicPlanPush(models.Model):
    """One "Send to Mic Tracker" of a day's plan (planner.mic_plan.push).
    The maps are what the next push matches on; the snapshots are what it
    pushed, so a value that differs now was changed in Mic Tracker."""
    day = models.ForeignKey(ShowDay, on_delete=models.CASCADE, related_name='mic_plan_pushes')
    plan = models.ForeignKey(MicPlan, on_delete=models.SET_NULL, null=True, blank=True, related_name='pushes')
    plan_version = models.PositiveIntegerField()
    pushed_at = models.DateTimeField(auto_now_add=True)
    pushed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    include_started = models.BooleanField(default=False)
    # {session key: MicSession pk}, {session key|rf: MicAssignment pk},
    # {slot key: PresenterSlot pk} (slot key: session key#appearance skey).
    sessions = models.JSONField(default=dict, blank=True)
    rows = models.JSONField(default=dict, blank=True)
    slots = models.JSONField(default=dict, blank=True)
    # As pushed: {pk: {name, start, end}}, {pk: {notes, mic_type}},
    # {pk: {presenter, session, rf, order, mic_type, notes}}.
    session_snapshot = models.JSONField(default=dict, blank=True)
    row_snapshot = models.JSONField(default=dict, blank=True)
    slot_snapshot = models.JSONField(default=dict, blank=True)
    # Every Mic Tracker row this push changed, as it was before (for a
    # revert): {'created': [[model, pk]], 'updated': [[model, pk, {field: old}]],
    # 'deleted': [[model, pk, {field: value}]]}.
    before = models.JSONField(default=dict, blank=True)
    # What it did, for the page: counts, kept slots, skipped sessions, labels.
    summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['day', '-pushed_at', '-id']
        verbose_name = 'Mic Plan push'

    def __str__(self):
        return f'{self.day} v{self.plan_version} sent {self.pushed_at:%Y-%m-%d %H:%M}'


class MicPlannerRowCheck(models.Model):
    """A walkthrough row someone confirmed (planner.mic_plan.walkthrough).
    ``row`` describes the showflow row (rowkey.describe), so a check follows
    its row through Re-read and Replace (importer.confirm moves it to the new
    part). ``digest`` is the row's raw text plus what its panel showed; a
    row whose digest no longer matches is reopened, and ``shown`` says what
    it showed then ("was → now")."""
    part = models.ForeignKey(ShowflowImport, on_delete=models.CASCADE, related_name='row_checks')
    row = models.JSONField(default=dict)
    digest = models.CharField(max_length=40)
    shown = models.JSONField(default=dict, blank=True)
    checked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    checked_by_name = models.CharField(max_length=150, blank=True)
    checked_at = models.DateTimeField()

    class Meta:
        ordering = ['part', 'id']
        verbose_name = 'Mic Planner row check'

    def __str__(self):
        return f'{self.part} line {self.row.get("line") or self.row.get("order")} checked by {self.checked_by_name}'


class MicPlannerDayOverride(models.Model):
    """A walkthrough decision that holds for a whole show day, not one row,
    and survives Re-read, Replace and re-import (it belongs to the day):

    not_a_person  ``key`` = the phrase's name_key ("hall and lobby"). The
                  parser drops the phrase wherever it appears that day.
    vog           ``key`` = ''. ``value`` = {'pack': 'body' | 'HH'}: the VOG
                  wears a pack all day; without it the VOG is no one's pack.
    """
    KIND_CHOICES = [('not_a_person', 'Not a person'), ('vog', 'VOG pack')]

    day = models.ForeignKey(ShowDay, on_delete=models.CASCADE, related_name='mic_plan_overrides')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    key = models.CharField(max_length=200, blank=True)
    value = models.JSONField(default=dict, blank=True)
    set_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    set_by_name = models.CharField(max_length=150, blank=True)
    set_at = models.DateTimeField()

    class Meta:
        ordering = ['day', 'kind', 'key']
        verbose_name = 'Mic Planner day override'
        constraints = [
            UniqueConstraint(fields=['day', 'kind', 'key'], name='uniq_mic_plan_day_override'),
        ]

    def __str__(self):
        return f'{self.day} {self.kind} {self.key}'.rstrip()
