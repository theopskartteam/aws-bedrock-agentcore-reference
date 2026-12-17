"""Customer notices by email, through an SNS topic.

Why SNS and not SES? SNS needs no sender verification: the topic has an email subscription and you click one confirm
link. SES is the upgrade when each customer needs their own address (guide 04 says how).
Nothing sensitive goes in a notice: the customer's name, the reference, and the plain outcome. The details
(and the underwriter's note) stay inside the app, behind the sign-in.
"""
import os

from .config import region
from .telemetry import log

OUTCOME = {
    "APPROVED": "Approved",
    "REJECTED": "Not approved",
    "RETURNED": "More information needed",
    "NEEDS_DOCUMENTS": "Documents needed",
}


def _ascii(text, limit):
    return " ".join(str(text).encode("ascii", "ignore").decode().split())[:limit]


def build_notice(customer_name, application_id, status, message):
    label = OUTCOME.get(status, status)
    subject = _ascii(f"NovaBank - {customer_name} - application {application_id}: {label}", 100)
    body = (f"Hello {customer_name},\n\n"
            f"Update on application {application_id}: {label}.\n{message}\n\n"
            "Sign in to NovaBank to read the details.\n\n"
            "(Demo notice. It contains no personal or financial details.)")
    return subject, body


class LogNotifier:
    """Used when no topic is set: the notice is written to the log, so nothing is lost and nothing is sent."""

    def send(self, subject, body):
        log("notice_not_sent", subject=subject)


class SnsNotifier:
    def __init__(self, topic_arn, client=None):
        self.topic_arn, self._client = topic_arn, client

    def send(self, subject, body):
        if self._client is None:
            import boto3
            self._client = boto3.client("sns", region_name=region())
        self._client.publish(TopicArn=self.topic_arn, Subject=subject, Message=body)
        log("notice_sent", subject=subject)


def get_notifier():
    arn = os.environ.get("NOVABANK_CUSTOMER_TOPIC_ARN")
    return SnsNotifier(arn) if arn else LogNotifier()
