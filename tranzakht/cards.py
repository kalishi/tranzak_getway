from datetime import date
from typing import Any, Dict, List, Optional, Union

from ._http import Resource
from ._validation import (
    Number,
    check_amount,
    check_choice,
    check_integer,
    check_text,
    date_param,
    is_secure_url,
    json_number,
    path_segment,
    raise_if,
)

DOCUMENT_TYPES = {"national_id", "passport", "drivers_license"}
CARD_STATUSES = {
    "pending_verification", "pending_funds", "provisioning", "active", "frozen", "canceled", "failed",
}
WIDGET_LAYOUTS = {"inline", "framed"}
WIDGET_PERMISSIONS = {"reveal", "freeze"}


class Cards(Resource):
    """
    Virtual USD cards. Use it as `client.cards`.

    There is NO test mode: this API only accepts live keys, and creating or
    recharging a card spends your real USD balance. Card numbers are never
    returned here, only shown by the Tranzak widget.
    """

    def get_balance(self) -> Dict[str, Any]:
        """Read your prepaid USD balance."""
        return self._request("GET", "/balance")

    # -------------------------------------------------------------- persons

    @staticmethod
    def _person(
        errors: Dict[str, Any],
        first_name: str,
        last_name: str,
        date_of_birth: Union[str, date],
        email: str,
        phone: str,
        document_type: str,
        reference: str,
    ) -> Dict[str, Any]:
        birth = date_param(errors, "date_of_birth", date_of_birth)
        if date_of_birth is None:
            errors["date_of_birth"] = ["date_of_birth is required."]
        check_choice(errors, "document_type", document_type or "", DOCUMENT_TYPES)
        person = {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": phone,
            "reference": reference,
        }
        for field, item in person.items():
            check_text(errors, field, item, 255, required=True)
        return {**person, "date_of_birth": birth, "document_type": document_type}

    def create_person(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: Union[str, date],
        email: str,
        phone: str,
        document_type: str,
        reference: str,
    ) -> Dict[str, Any]:
        """
        Register the future owner of a card, then send them to `verification["url"]`.

        `reference` is your own identifier for this person: sending the same one
        again with the same details duplicates nothing.
        """
        errors: Dict[str, Any] = {}
        payload = self._person(
            errors, first_name, last_name, date_of_birth, email, phone, document_type, reference
        )
        raise_if(errors, "Invalid person.")
        return self._request("POST", "/persons", json_body=payload)

    def list_persons(self) -> Dict[str, Any]:
        """List the persons you registered."""
        return self._request("GET", "/persons")

    def get_person(self, person_id: str) -> Dict[str, Any]:
        """Read a person and their `kyc_status`."""
        return self._request("GET", f"/persons/{path_segment(person_id, 'person_id')}")

    def update_person(
        self,
        person_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        date_of_birth: Union[str, date, None] = None,
    ) -> Dict[str, Any]:
        """Correct a person who is not verified yet. Returns a new verification link."""
        errors: Dict[str, Any] = {}
        check_text(errors, "first_name", first_name, 255)
        check_text(errors, "last_name", last_name, 255)
        fields = {
            "first_name": first_name,
            "last_name": last_name,
            "date_of_birth": date_param(errors, "date_of_birth", date_of_birth),
        }
        payload = {key: item for key, item in fields.items() if item is not None}
        if not payload and not errors:
            errors["person"] = ["Send at least one of first_name, last_name, date_of_birth."]
        raise_if(errors, "Invalid person.")
        return self._request("PATCH", f"/persons/{path_segment(person_id, 'person_id')}", json_body=payload)

    def create_verification_link(self, person_id: str) -> Dict[str, Any]:
        """Get a new verification link for a person who lost it, or whose check failed."""
        return self._request("POST", f"/persons/{path_segment(person_id, 'person_id')}/verification-link")

    # ---------------------------------------------------------------- cards

    def request_card(
        self,
        reference: str,
        initial_amount: Number,
        first_name: str,
        last_name: str,
        date_of_birth: Union[str, date],
        email: str,
        phone: str,
        document_type: str,
    ) -> Dict[str, Any]:
        """
        Register a person and request their card in one call. CHARGES your USD
        balance at once (fee + `initial_amount`, 5.00 to 2000.00 USD); refunded in
        full if the identity check is refused or not completed.

        `reference` is unique per card: sending it again never charges twice.
        """
        errors: Dict[str, Any] = {}
        value = check_amount(errors, "initial_amount", initial_amount, minimum=5)
        payload = self._person(
            errors, first_name, last_name, date_of_birth, email, phone, document_type, reference
        )
        raise_if(errors, "Invalid card request.")
        payload["initial_amount"] = str(value)  # This endpoint documents a string.
        return self._request("POST", "/cards/requests", json_body=payload)

    def authorize_card(self, person_id: str, reference: str) -> Dict[str, Any]:
        """
        Step 1 of a card creation: get the exact cost and a token valid for 5
        minutes. Charges nothing. `reference` is unique per card.
        """
        errors: Dict[str, Any] = {}
        check_text(errors, "person_id", person_id, 255, required=True)
        check_text(errors, "reference", reference, 100, required=True)
        raise_if(errors, "Invalid card authorization request.")
        return self._request(
            "POST", "/cards/authorize", json_body={"person_id": person_id, "reference": reference}
        )

    def create_card(self, authorization_token: str) -> Dict[str, Any]:
        """
        Step 2: CHARGES your USD balance and creates the card. Sending the same token
        again returns the same card.
        """
        return self._request("POST", "/cards", json_body=self._token(authorization_token))

    @staticmethod
    def _token(authorization_token: str) -> Dict[str, Any]:
        errors: Dict[str, Any] = {}
        check_text(errors, "authorization_token", authorization_token, 4096, required=True)
        raise_if(errors, "Invalid authorization token.")
        return {"authorization_token": authorization_token}

    def list_cards(
        self, person_id: Optional[str] = None, status: Optional[str] = None, per_page: Optional[int] = None
    ) -> Dict[str, Any]:
        """List your cards, newest first."""
        errors: Dict[str, Any] = {}
        check_text(errors, "person_id", person_id, 255)
        check_choice(errors, "status", status, CARD_STATUSES)
        if per_page is not None:
            check_integer(errors, "per_page", per_page, 1, 100)
        raise_if(errors, "Invalid card list request.")
        params = {"person_id": person_id, "status": status, "per_page": per_page}
        return self._request("GET", "/cards", params={k: v for k, v in params.items() if v is not None})

    def get_card(self, card_id: str) -> Dict[str, Any]:
        """Read a card: status, last 4 digits and balance."""
        return self._request("GET", self._card(card_id))

    def list_transactions(self, card_id: str) -> Dict[str, Any]:
        """List purchases, refunds, holds and declined attempts of a card."""
        return self._request("GET", self._card(card_id, "/transactions"))

    def freeze_card(self, card_id: str) -> Dict[str, Any]:
        """Freeze a card: every purchase is refused."""
        return self._request("POST", self._card(card_id, "/freeze"))

    def unfreeze_card(self, card_id: str) -> Dict[str, Any]:
        """Unfreeze a card that you or its user froze."""
        return self._request("POST", self._card(card_id, "/unfreeze"))

    def revoke_card(self, card_id: str) -> Dict[str, Any]:
        """
        Ask Tranzak to cancel a card FOR GOOD. It is frozen at once, and you cannot
        unfreeze it while the request is open.
        """
        return self._request("POST", self._card(card_id, "/revocations"))

    def get_revocations(self, card_id: str) -> Dict[str, Any]:
        """Read the state of the revocation requests of a card."""
        return self._request("GET", self._card(card_id, "/revocations"))

    # ------------------------------------------------------------ recharges

    def authorize_recharge(self, card_id: str, amount: Number, reference: str) -> Dict[str, Any]:
        """
        Step 1 of a recharge (10 USD at least): get the exact cost and a token valid
        for 5 minutes. Charges nothing. `reference` is unique per recharge.
        """
        errors: Dict[str, Any] = {}
        value = check_amount(errors, "amount", amount)
        check_text(errors, "reference", reference, 100, required=True)
        raise_if(errors, "Invalid recharge authorization request.")
        assert value is not None
        payload = {"amount": json_number(value), "reference": reference}
        return self._request("POST", self._card(card_id, "/recharges/authorize"), json_body=payload)

    def recharge_card(self, card_id: str, authorization_token: str) -> Dict[str, Any]:
        """
        Step 2: CHARGES your USD balance and loads the card. Sending the same token
        again returns the same recharge.
        """
        path = self._card(card_id, "/recharges")
        return self._request("POST", path, json_body=self._token(authorization_token))

    def list_recharges(self, card_id: str) -> Dict[str, Any]:
        """List the recharges of a card, newest first."""
        return self._request("GET", self._card(card_id, "/recharges"))

    # --------------------------------------------------------------- widget

    def create_widget_session(
        self,
        card_id: str,
        origin: Optional[str] = None,
        layout: Optional[str] = None,
        native: bool = False,
        permissions: Optional[List[str]] = None,
        style: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Create a single-use session (5 minutes) to show a card to its owner.

        CHECK FIRST that the logged-in user owns this card: the session lets its
        holder see it. For a website, `origin` is one of your declared widget
        domains; for a mobile app, pass `native=True` instead.
        """
        errors: Dict[str, Any] = {}
        payload: Dict[str, Any] = {}
        if native:
            if origin is not None or layout is not None:
                errors["native"] = ["origin and layout only apply to websites."]
            payload["client"] = "native"
        else:
            if not is_secure_url(origin):
                errors["origin"] = ["origin must be an https URL (http is only accepted for localhost)."]
            payload["origin"] = origin
            check_choice(errors, "layout", layout, WIDGET_LAYOUTS)
            if layout is not None:
                payload["layout"] = layout
        if permissions is not None:
            if not isinstance(permissions, (list, tuple)) or not set(permissions) <= WIDGET_PERMISSIONS:
                errors["permissions"] = ["permissions must be a list among: freeze, reveal."]
            payload["permissions"] = permissions
        if style is not None:
            payload["style"] = style
        raise_if(errors, "Invalid widget session request.")
        return self._request("POST", self._card(card_id, "/widget-sessions"), json_body=payload)

    @staticmethod
    def _card(card_id: str, suffix: str = "") -> str:
        return f"/cards/{path_segment(card_id, 'card_id')}{suffix}"
