from rest_framework import serializers


class AssistantRequestSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000)
    conversation_id = serializers.UUIDField(required=False, allow_null=True)


class AssistantSerializer(serializers.Serializer):
    text = serializers.CharField()
    conversation_id = serializers.UUIDField()
