from rest_framework import serializers


class JsonTextField(serializers.CharField):
    """Accept JSON strings without coercing numbers or invalid Unicode."""

    def to_internal_value(self, data):
        if not isinstance(data, str) or "\0" in data:
            self.fail("invalid")
        try:
            data.encode("utf-8")
        except UnicodeEncodeError:
            self.fail("invalid")
        return super().to_internal_value(data)
