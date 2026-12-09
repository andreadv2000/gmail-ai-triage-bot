import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.classifier import Classifier, output_schema
from app.config import Settings
from app.models import Classification, Email


def result(message_id="m1", **changes):
    raw = dict(
        message_id=message_id,
        labels=["Promozioni"],
        action_required=False,
        keep=False,
        promotional=True,
        promotional_confidence=0.99,
        protected_content=False,
        summary="Sale",
        reasoning_summary="Commercial sale",
    )
    raw.update(changes)
    return raw


def test_strict_account_schema_and_manual_operational_labels():
    settings = Settings(_env_file=None)
    for account in settings.accounts:
        schema = output_schema(account)["properties"]["results"]["items"]
        assert schema["properties"]["labels"]["items"]["enum"] == list(account.labels)
        assert schema["additionalProperties"] is False
    value = Classification(**result(action_required=True, keep=True))
    assert value.applied_labels == ["Promozioni"]
    assert value.manual_labels == ["🔴 Azione richiesta", "📌 Da conservare"]


@pytest.mark.parametrize(
    "results",
    [
        [result(labels=["invented"])],
        [result(message_id="other")],
        [],
        [result(), result()],
        [result(promotional_confidence=1.1)],
        [result(keep="false")],
        [result(extra="no")],
    ],
)
def test_invalid_output_rejected(results):
    client = MagicMock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=json.dumps({"results": results}),
    )
    settings = Settings(_env_file=None)
    with pytest.raises(ValueError):
        Classifier(settings, client).classify(settings.accounts[0], [Email("m1", 0)])


def test_responses_api_strict_format_and_no_storage():
    client = MagicMock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=json.dumps({"results": [result()]}),
    )
    settings = Settings(_env_file=None)
    values = Classifier(settings, client).classify(settings.accounts[0], [Email("m1", 0)])
    assert values["m1"].promotional
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["store"] is False
    assert kwargs["text"]["format"]["strict"] is True


def test_classifier_filters_labels_without_direct_evidence():
    client = MagicMock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=json.dumps(
            {
                "results": [
                    result(
                        labels=["Sicurezza & Account", "Salzburg", "Università"],
                        action_required=True,
                        keep=True,
                    )
                ]
            }
        ),
    )
    settings = Settings(_env_file=None)
    email = Email(
        "m1",
        0,
        sender="OpenAI <noreply@example.com>",
        subject="New sign-in to your OpenAI account",
        body="A sign-in was detected from Hallein.",
    )
    value = Classifier(settings, client).classify(settings.accounts[0], [email])["m1"]
    assert value.labels == ["Sicurezza & Account"]
    assert value.manual_labels == ["🔴 Azione richiesta", "📌 Da conservare"]


def test_classifier_labels_outlier_even_when_model_omits_work_label():
    client = MagicMock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=json.dumps(
            {"results": [result(labels=[], promotional=False, promotional_confidence=0)]}
        ),
    )
    settings = Settings(_env_file=None)
    email = Email("m1", 0, sender="Outlier AI <no-reply@outlier.ai>", subject="Project update")
    value = Classifier(settings, client).classify(settings.accounts[0], [email])["m1"]
    assert value.labels == ["Lavoro e carriera"]
