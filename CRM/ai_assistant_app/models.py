import uuid
from django.db import models


from auth_app.models import User


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    messages = models.JSONField(default=list, blank=True)
    version = models.PositiveIntegerField(default=0)   # захист від одночасних запитів
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="ai_conversations"
    )

    class Meta:
        indexes = [models.Index(fields=["user", "-updated_at"])]
