from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone

import logging

from CRM.permissions import IsSalesRep
from .serializers import AssistantSerializer, AssistantRequestSerializer
from .services.assistant_anthropic import run_agent
from .models import Conversation

logger = logging.getLogger('Agent')

MAX_TURNS_PER_CONVERSATION = 30


class AIAssistantView(APIView):
    permission_classes = [IsSalesRep]

    def post(self, request):
        req = AssistantRequestSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        text = req.validated_data["text"]
        conversation_id = req.validated_data.get("conversation_id")

        if conversation_id:
            # лише діалоги цього користувача: чужий id дасть 404
            conversation = get_object_or_404(Conversation, id=conversation_id, user=request.user)
        else:
            conversation = Conversation(user=request.user)   # зберігаємо лише після успішного ходу

        if conversation.turns >= MAX_TURNS_PER_CONVERSATION:
            return Response({"error": "Діалог надто довгий. Почніть новий."},
                            status=status.HTTP_409_CONFLICT)

        try:
            response_data = run_agent(request.user, text, history=conversation.messages)
        except Exception as e:
            logger.error(f"Agent error: {e}")
            response_data = None

        if not response_data:
            return Response({"error": "Виникла помилка під час обробки запиту. Спробуйте пізніше."},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        if conversation._state.adding:
            conversation.messages = response_data["messages"]
            conversation.version = 1
            conversation.save()
        else:
            # оптимістичне блокування: якщо діалог оновили паралельним запитом, не перезаписуємо
            updated = Conversation.objects.filter(
                id=conversation.id, version=conversation.version
            ).update(messages=response_data["messages"],
                     version=F("version") + 1,
                     updated_at=timezone.now())
            if not updated:
                return Response({"error": "Діалог оновлено іншим запитом. Повторіть."},
                                status=status.HTTP_409_CONFLICT)

        serializer = AssistantSerializer(
            {"text": response_data["text"], "conversation_id": conversation.id}
        )
        return Response(serializer.data)
