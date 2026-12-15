"""The message templates this product sends.

WhatsApp only lets a business start a conversation with an approved template. Every name here must
exist, with the same body and the same number of variables, in the client's Meta Business account
(see docs/runbooks). Free text from a person or from the AI goes into a variable, never around it.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import Unprocessable


@dataclass(frozen=True)
class Template:
    name: str
    category: str  # utility, marketing or authentication
    body: str
    params: tuple[str, ...]
    language: str = "en"

    def render(self, values: dict[str, str]) -> str:
        missing = [p for p in self.params if p not in values]
        if missing:
            raise Unprocessable(f"Template {self.name} needs: {', '.join(missing)}")
        text = self.body
        for index, name in enumerate(self.params, start=1):
            text = text.replace(f"{{{{{index}}}}}", str(values[name]))
        return text

    def ordered(self, values: dict[str, str]) -> list[str]:
        self.render(values)  # checks nothing is missing
        return [str(values[p]) for p in self.params]


_ALL = [
    Template(
        "otp_code",
        "authentication",
        "{{1}} is your verification code for {{2}}. It expires in 10 minutes.",
        ("code", "restaurant"),
    ),
    Template(
        "reservation_confirmed",
        "utility",
        "Hi {{1}}, your table for {{2}} at {{3}} is confirmed for {{4}}. See you soon!",
        ("name", "guests", "restaurant", "when"),
    ),
    Template(
        "reservation_reminder",
        "utility",
        "Hi {{1}}, a reminder of your table at {{2}} today at {{3}}. Reply here if plans change.",
        ("name", "restaurant", "time"),
    ),
    Template(
        "visit_thanks",
        "utility",
        "Thanks for dining at {{1}}, {{2}}! Tell us how it was: {{3}}",
        ("restaurant", "name", "link"),
    ),
    Template(
        "offer",
        "marketing",
        "Hi {{1}}, {{2}} Show this message or use code {{3}} at {{4}}. Valid till {{5}}. "
        "Reply STOP to opt out.",
        ("name", "message", "code", "restaurant", "valid_till"),
    ),
    Template(
        "birthday_offer",
        "marketing",
        "Happy birthday {{1}}! Enjoy {{2}} at {{3}} this week with code {{4}}. "
        "Reply STOP to opt out.",
        ("name", "message", "restaurant", "code"),
    ),
    Template(
        "winback",
        "marketing",
        "Hi {{1}}, we miss you at {{2}}. {{3}} Use code {{4}} by {{5}}. Reply STOP to opt out.",
        ("name", "restaurant", "message", "code", "valid_till"),
    ),
    Template(
        "owner_alert",
        "utility",
        "Alert from {{1}}: {{2}}",
        ("restaurant", "text"),
    ),
]

TEMPLATES: dict[str, Template] = {t.name: t for t in _ALL}


def get_template(name: str) -> Template:
    try:
        return TEMPLATES[name]
    except KeyError:
        raise Unprocessable(f"Unknown message template: {name}") from None
