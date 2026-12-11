"""Shared names for the special whole-chapter generation scope."""

OVERALL_TOPIC_NAME = "Overall"
OVERALL_TOPIC_CODE = "__OVERALL__"


def is_overall_topic(topic_name: str, topic_code: str | None = None) -> bool:
    """Return whether a topic represents the automatic whole-PDF scope."""
    return topic_code == OVERALL_TOPIC_CODE or topic_name.strip().casefold() == "overall"
