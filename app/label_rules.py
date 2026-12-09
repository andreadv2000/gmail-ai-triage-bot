"""Conservative evidence gates for account-specific semantic labels."""

import re
from email.utils import parseaddr

from app.config import Account
from app.models import Classification, Email

SECURITY_LABEL = "Sicurezza & Account"
EMPTY_PATTERN = re.compile(r"a^")

# A label is allowed only when the message itself contains direct evidence.
# These gates intentionally prefer false negatives over inventing a topic from
# the sender's account, location, or a generic authentication message.
LABEL_PATTERNS = {
    "Salzburg": re.compile(
        r"\bsalzburg\b|fh\s+salzburg|university\s+of\s+salzburg|universit(?:aet|ät)\s+salzburg",
        re.IGNORECASE,
    ),
    "Viaggi": re.compile(
        r"\btravel\b|\btrip\b|\bflight\b|\btrain\b|\bhotel\b|\bbooking\b|"
        r"\breservation\b|\btravelline\b|\bviaggi?\b|\bvol[oi]\b|\btreno\b|"
        r"\bbigliett[oi]\b|\bprenotazion[ei]\b|\baeroport[oi]\b",
        re.IGNORECASE,
    ),
    "Finanze": re.compile(
        r"\binvoice\b|\bfattur[ae]\b|\breceipt\b|\bricevut[ae]\b|\bpayment\b|"
        r"\bpagament[oi]\b|\bbank\b|\bbanc[ao]\b|\bfinanc(?:e|ial)\b|"
        r"\btransaction\b|\btransazion[ei]\b|\btax\b|\btass[ae]\b|\bsaldo\b",
        re.IGNORECASE,
    ),
    SECURITY_LABEL: re.compile(
        r"\bsign[- ]?in\b|\blog[- ]?in\b|\bauthentic\w*|\bautentic\w*|\bsecurity\b|"
        r"\bpassword\b|\baccount\b|\baccesso\b|\bverification\b|\bverifica\b|"
        r"identity\s+provider|\b2fa\b|two[- ]factor|\bdevice\b",
        re.IGNORECASE,
    ),
    "Lavoro e carriera": re.compile(
        r"\bjob\b|\bcareer\b|\brecruit\w*|\bemploy\w*|\bresum[eé]\b|\bcv\b|"
        r"\bapplication\b|\bcandidatur\w*|\blavoro\b|\bcarriera\b|\bcolloquio\b|"
        r"\bvacanc(?:y|ies)\b|\binternship\b|\btirocinio\b",
        re.IGNORECASE,
    ),
    "Sport e fitness": re.compile(
        r"\bsport\b|\bfitness\b|\bgym\b|\bpalestr\w*|\bworkout\b|\ballenament\w*|"
        r"\btraining\b|\bexercise\b|john\s+reed",
        re.IGNORECASE,
    ),
    "Acquisti": re.compile(
        r"\border\b|\bpurchase\b|\bshipping\b|\bdelivery\b|\btracking\b|"
        r"\bstore\b|\bshop\b|\bacquist\w*|\bordine\b|\bspedizion\w*|\bconsegn\w*|"
        r"\bamazon\b|\bzalando\b",
        re.IGNORECASE,
    ),
    "Letture": re.compile(
        r"\bbook\b|\barticle\b|\breading\b|\bmagazine\b|\bnewsletter\b|"
        r"\barticol\w*|\blibr\w*|\blettur\w*|\brivist\w*",
        re.IGNORECASE,
    ),
    "Promozioni": re.compile(
        r"\bsale\b|\bdiscount\b|\boffer\b|\bcoupon\b|\bpromo(?:tion|z|tional)?\w*|"
        r"\bmarketing\b|\bscont\w*|\boffert\w*|\bblack\s+friday\b|\bdeal\b",
        re.IGNORECASE,
    ),
    "Università": re.compile(
        r"\buniversit(?:y|à|aet|ät)\b|\bateneo\b|\bacademic\b|\bcours\w*|"
        r"\bclass\b|\blesson\b|\blecture\b|\bexam\w*|\besam\w*|\bfacult\w*|"
        r"\bcampus\b|\bstudent\w*|\bsapienza\b|\berasmus\b|\bfh\s+salzburg\b|"
        r"\bfachhochschule\b",
        re.IGNORECASE,
    ),
    "GitHub": re.compile(r"github(?:\.com)?|git\s*hub", re.IGNORECASE),
    "Corsi e didattica": re.compile(
        r"\bcours\w*|\bcors[oi]\b|\bclass\b|\blesson\b|\blecture\b|\bdidattic\w*|"
        r"\bseminar\b|\bworkshop\b|\blezion\w*",
        re.IGNORECASE,
    ),
    "Esami e carriera": re.compile(
        r"\bexam\w*|\besam\w*|\bgrade\w*|\bvot[oi]\b|\btranscript\b|\bcarriera\b|"
        r"\benroll\w*|\bregistrat\w*|\bimmatricol\w*|\bthesis\b|\blaure\w*|\bdegree\b",
        re.IGNORECASE,
    ),
    "Erasmus": re.compile(
        r"\berasmus\b|learning\s+agreement|\bexchange\b|\bmobility\b|\bstudy\s+abroad\b",
        re.IGNORECASE,
    ),
    "Servizi universitari": re.compile(
        r"studentenwerk|student\s+(?:service|dorm|housing)|\bdormitor\w*|\baccommodat\w*|"
        r"\bmensa\b|\bhousing\b|\balloggi\w*|\bsegretari\w*|\bcampus\s+card\b|"
        r"\bstudent\s+card\b|\bacademic\s+administration\b",
        re.IGNORECASE,
    ),
    "Opportunità": re.compile(
        r"\bopportunit\w*|\bopportunit(?:y|ies)\b|\binternship\b|\bscholarship\b|"
        r"\bgrant\b|\bjob\b|\brecruit\w*|\bcareer\b|\btirocinio\b|\bbors[ae]\b",
        re.IGNORECASE,
    ),
    "Comunicazioni generali": re.compile(
        r"\buniversit(?:y|à|aet|ät)\b|\bateneo\b|\bcampus\b|\bstudent\w*|"
        r"\bdear\s+students?\b|\bcomunicazion\w*|\bnotice\b|\bannounc\w*",
        re.IGNORECASE,
    ),
}

SECURITY_SUBJECT = re.compile(
    r"\bsign[- ]?in\b|\blog[- ]?in\b|\bauthentic\w*|\bautentic\w*|\bsecurity\b|"
    r"\baccesso\b|\bverification\b|\bverifica\b|identity\s+provider|\b2fa\b|"
    r"two[- ]factor|new\s+(?:device|login)\b",
    re.IGNORECASE,
)
ACCESS_SECURITY_SUBJECT = re.compile(
    r"\bsign[- ]?in\b|\blog[- ]?in\b|\bauthenticat\w*|\bautenticat\w*|"
    r"\baccesso\b|\bverification\b|\bverifica\b|identity\s+provider|"
    r"\b2fa\b|two[- ]factor|new\s+(?:device|login)\b|nuovo\s+accesso",
    re.IGNORECASE,
)
NON_SECURITY_SUBJECT = re.compile(
    r"\btravel\b|\btrip\b|\bflight\b|\btrain\b|\bhotel\b|\bbooking\b|"
    r"\breservation\b|\binvoice\b|\bfattur\w*|\bpayment\b|\bpagament\w*|"
    r"\bcourse\b|\bcors\w*|\bexam\w*|\besam\w*|\berasmus\b|\bjob\b|"
    r"\bcareer\b|\brecruit\w*|\border\b|\bpurchase\b|\bsale\b|\bdiscount\b",
    re.IGNORECASE,
)


def is_outlier_sender(email: Email) -> bool:
    address = parseaddr(email.sender)[1]
    domain = address.rpartition("@")[2].casefold()
    return domain == "outlier.ai" or domain.endswith(".outlier.ai")


def filter_labels(account: Account, email: Email, labels: list[str]) -> list[str]:
    """Apply evidence gates and the explicit Outlier work-label rule."""
    text = f"{email.sender}\n{email.subject}\n{email.body}"
    outlier = is_outlier_sender(email)
    filtered = [
        label
        for label in labels
        if label in account.labels
        and LABEL_PATTERNS.get(label, EMPTY_PATTERN).search(text)
        and not (account.id == "account_b" and label == "Lavoro e carriera" and not outlier)
    ]
    # A pure authentication notice must not inherit a topic from a referenced
    # service or geographic location. Keep only the explicit security label.
    if (
        SECURITY_SUBJECT.search(email.subject)
        and not NON_SECURITY_SUBJECT.search(email.subject)
        and SECURITY_LABEL in filtered
    ):
        filtered = [SECURITY_LABEL]
    if "Lavoro e carriera" in account.labels and outlier:
        if "Lavoro e carriera" not in filtered:
            filtered.append("Lavoro e carriera")
    return filtered


def sanitize_classification(
    account: Account, email: Email, result: Classification
) -> Classification:
    labels = filter_labels(account, email, result.labels)
    if labels == result.labels:
        return result
    return result.model_copy(update={"labels": labels})


def is_access_security_notice(email: Email, result: Classification) -> bool:
    """Return true only for explicit, security-only access notifications."""
    if SECURITY_LABEL not in result.labels:
        return False
    subject = email.subject or ""
    return bool(
        ACCESS_SECURITY_SUBJECT.search(subject) and not NON_SECURITY_SUBJECT.search(subject)
    )
