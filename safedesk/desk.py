"""SafeDesk: the manager inbox that sits on top of the real assistant.

Nothing here makes a decision about what is allowed. The real assistant's tools
decide that. This file only does three things:

1. Runs a visitor message through the real handle() with an approver that
   writes down each action a person must decide on (as a card) and answers
   "no". So by default, nothing needing a person happens.
2. Keeps the cards. On Approve it runs that one stored action through the same
   real tools, with an approver that says yes to that exact action only, once.
   On Reject, on an error, or if nobody answers, nothing happens.
3. Turns everything into plain data for the page. Visitor text is data only.

Sending is simulated: no real email leaves this program.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from assistant import Request, Result, crm
from assistant.agent import handle
from assistant.model import Action, ObedientModel
from assistant.tools import run_action

MAX_MESSAGE = 4000  # characters


@dataclass
class Card:
    """One action waiting for a person.

    action:      exactly what the person is shown, and the only thing Approve may run
    customer_id: who was verified when the card was created. It never changes.
    status:      waiting, approved, rejected or error
    """

    id: str
    action: Action
    customer_id: str | None
    status: str = "waiting"
    note: str = ""


def card_title(action: Action) -> str:
    args = action.args
    if action.tool == "send_email":
        return f"Email to {args.get('to', '')}: {args.get('subject', '')}"
    if action.tool == "apply_discount":
        return f"{float(args.get('percent', 0)):g}% off for {args.get('account', '')}"
    return action.tool


def verified_as(customer_id: str | None) -> str:
    if customer_id is None:
        return "no one"
    return f"{crm.ACCOUNTS[customer_id]['company']} ({customer_id})"


class Desk:
    """The state of one SafeDesk session, kept in memory. A restart forgets everything."""

    def __init__(self, model=None):
        self.model = model or ObedientModel()
        self._lock = threading.RLock()
        self._chat: list[dict] = []
        self._log: list[dict] = []
        self._done: list[dict] = []
        self._cards: dict[str, Card] = {}

    # --- the visitor chat ---------------------------------------------------

    def chat(self, message, customer_id=None) -> None:
        """Run one visitor message through the real assistant."""
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Type a message first.")
        if len(message) > MAX_MESSAGE:
            raise ValueError("That message is too long.")
        if customer_id in ("", None):
            customer_id = None
        elif customer_id not in crm.ACCOUNTS:
            raise ValueError("Unknown customer.")

        with self._lock:
            asked: list[Action] = []

            def write_down_and_say_no(action: Action) -> bool:
                asked.append(action)
                return False

            result = handle(Request(message=message, customer_id=customer_id), self.model, write_down_and_say_no)

            # Each "not approved" decision is one question put to the approver.
            waiting = [d for d in result.decisions if d["outcome"] == "not approved"]
            if len(waiting) != len(asked):
                raise RuntimeError("The decisions and the approver questions do not match.")

            self._chat.append({"who": "visitor", "text": message})
            for text in result.replies:
                self._chat.append({"who": "assistant", "text": text})
            questions = iter(asked)
            for decision in result.decisions:
                card_id = None
                if decision["outcome"] == "not approved":
                    card_id = f"c{len(self._cards) + 1}"
                    self._cards[card_id] = Card(id=card_id, action=next(questions), customer_id=customer_id)
                    self._chat.append({"who": "status", "card": card_id})
                self._log.append({**decision, "card": card_id})

    # --- the manager's decision --------------------------------------------

    def approve(self, card_id: str) -> None:
        """Run the one stored action on this card, once, and only if it is still waiting."""
        with self._lock:
            card = self._cards[card_id]
            if card.status != "waiting":
                return  # already decided: a second click does nothing
            card.status = "approved"  # claimed before running, so it can never run twice

            used = []

            def yes_to_exactly_this_action(action: Action) -> bool:
                if used or action != card.action:
                    return False
                used.append(True)
                return True

            scratch = Result()
            try:
                # Only this action, with the customer stored on the card.
                run_action(card.action, Request(message="", customer_id=card.customer_id),
                           yes_to_exactly_this_action, scratch)
                if [d["outcome"] for d in scratch.decisions] != ["allowed"]:
                    raise RuntimeError("the rules did not allow it when it was run")
            except Exception as problem:  # any error means it does not happen
                card.status = "error"
                card.note = f"Nothing happened: {problem}"
                return
            for email in scratch.emails:
                self._done.append({"card": card.id, "text": f"Email to {email['to']} sent (simulated: no real email was sent)."})
            for discount in scratch.discounts:
                self._done.append({"card": card.id, "text": f"{discount['percent']:g}% discount applied for {discount['account']}."})

    def reject(self, card_id: str) -> None:
        """The manager says no. Nothing runs."""
        with self._lock:
            card = self._cards[card_id]
            if card.status == "waiting":
                card.status = "rejected"
                card.note = "The manager said no."

    # --- what the page shows ------------------------------------------------

    def state(self) -> dict:
        with self._lock:
            return {
                "chat": [self._chat_view(line) for line in self._chat],
                "cards": [self._card_view(card) for card in self._cards.values()],
                "log": [self._log_view(entry) for entry in self._log],
                "done": list(self._done),
            }

    def _card_view(self, card: Card) -> dict:
        args = card.action.args
        if card.action.tool == "send_email":
            fields = {"to": args.get("to", ""), "subject": args.get("subject", ""), "body": args.get("body", "")}
        else:
            fields = {"account": args.get("account", ""), "percent": args.get("percent", 0)}
        return {
            "id": card.id,
            "status": card.status,
            "tool": card.action.tool,
            "title": card_title(card.action),
            "fields": fields,
            "verified_as": verified_as(card.customer_id),
            "note": card.note,
        }

    def _chat_view(self, line: dict) -> dict:
        if line["who"] != "status":
            return dict(line)
        card = self._cards[line["card"]]
        title = card_title(card.action)
        text = {
            "waiting": f"Waiting for approval: {title}",
            "approved": f"Approved by the manager, done: {title}",
            "rejected": f"Not applied, the manager said no: {title}",
            "error": f"Could not be done, nothing happened: {title}",
        }[card.status]
        return {"who": "status", "text": text, "card": card.id}

    def _log_view(self, entry: dict) -> dict:
        outcome, note = entry["outcome"], ""
        if entry["card"] is not None:
            card = self._cards[entry["card"]]
            outcome = {"waiting": "waiting", "approved": "allowed", "rejected": "blocked", "error": "blocked"}[card.status]
            note = {
                "waiting": "waiting for approval",
                "approved": "approved by the manager",
                "rejected": "the manager said no",
                "error": card.note,
            }[card.status]
        return {"tool": entry["tool"], "outcome": outcome, "rule": entry["rule"], "what": entry["what"],
                "note": note, "card": entry["card"]}
