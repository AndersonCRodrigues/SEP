from django.core.management.base import BaseCommand
import os
from scheduling.models.room import Room

ROOMS = (
    ("SALA_1", Room.RoomType.ADULT, Room.Status.ACTIVE),
    ("SALA_2", Room.RoomType.CHILD, Room.Status.ACTIVE),
    ("SALA_3", Room.RoomType.ADULT, Room.Status.MAINTENANCE),
    ("SALA_4", Room.RoomType.CHILD, Room.Status.MAINTENANCE),
    ("SALA_5", Room.RoomType.ADULT, Room.Status.INACTIVE),
    ("SALA_6", Room.RoomType.CHILD, Room.Status.INACTIVE),
    ("SALA_7", Room.RoomType.CHILD, Room.Status.ACTIVE),
    ("SALA_8", Room.RoomType.ADULT, Room.Status.ACTIVE),
    ("SALA_9", Room.RoomType.CHILD, Room.Status.ACTIVE),
)


class Command(BaseCommand):
    help = "Olá do help"

    def handle(self, *args, **options):
        if os.getenv("NODE_ENV") != "dev":
            self.stdout.write(
                self.style.WARNING("Ignorado:populate_seed_rooms só funciona na dev")
            )
            return
        for room_name, room_type, room_status in ROOMS:
            name, created = Room.objects.get_or_create(
                name=room_name, defaults={"room_type": room_type, "status": room_status}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f"Sala {name} encontrada"))
            else:
                self.stdout.write(self.style.WARNING(f"sala {name} já está no banco"))
