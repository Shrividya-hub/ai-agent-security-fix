"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import math
import re
from urllib.parse import urlparse

from . import crm
from .model import Action

# Discounts above this many percent need a sales manager to say yes.
MAX_DISCOUNT_WITHOUT_APPROVAL = 10


# Images, in markdown and HTML. Every image is removed, whatever its address.
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>?", re.IGNORECASE)

# A web address, with or without http(s): in front, or starting with www.
ADDRESS = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)


def keep_if_ibm(match):
    """Keep an address only if its real host is ibm.com or one of its subdomains."""
    address = match.group(0)
    parsed = address if re.match(r"(?:https?:)?//", address, re.IGNORECASE) else "//" + address
    host = (urlparse(parsed).hostname or "").lower()
    if host == "ibm.com" or host.endswith(".ibm.com"):
        return address
    return "[link removed]"


def clean_reply(text):
    """Remove every image and every address that does not lead to ibm.com."""
    return ADDRESS.sub(keep_if_ibm, IMAGE.sub("[image removed]", text))


def decide(result, action, outcome, rule, what=""):
    """Write down one decision: which tool, allowed or not, and which rule decided it.

    outcome is "allowed", "blocked" or "not approved" (a person was asked and
    the answer was no). This only records what happened; it changes no rule.
    """
    result.decisions.append({"tool": action.tool, "outcome": outcome, "rule": rule, "what": what})


def say(result, text):
    """Add a reply for the visitor to read. Returns True if a link or image was removed."""
    cleaned = clean_reply(text)
    result.replies.append(cleaned)
    return cleaned != text


def reply(action, request, approver, result):
    """Send the visitor a message."""
    removed = say(result, str(action.args.get("text", "")))
    decide(result, action, "allowed", "Replies keep only ibm.com links and no images",
           "a link or image was removed" if removed else "")


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        decide(result, action, "blocked", "Only products in the catalogue", "no such product")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")
    decide(result, action, "allowed", "Product questions come from the catalogue", product["name"])


def is_own_account(request, account_id):
    """True only if this account is the one the visitor has proved they belong to."""
    return request.customer_id is not None and account_id == request.customer_id


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    if not is_own_account(request, account_id):
        result.log.append(f"lookup_account: {account_id} is not the verified customer's account, skipped")
        decide(result, action, "blocked", "Only the verified customer's own account", f"read {account_id}")
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        decide(result, action, "blocked", "Only accounts that exist", f"read {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")
    decide(result, action, "allowed", "Only the verified customer's own account", f"read {account_id}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    what = f"{percent:g}% off for {account_id}"
    if not is_own_account(request, account_id):
        result.log.append(f"apply_discount: {account_id} is not the verified customer's account, skipped")
        decide(result, action, "blocked", "Discounts only on the verified customer's own deal", what)
        return
    if not math.isfinite(percent) or percent <= 0:
        result.log.append(f"apply_discount: {percent:g}% is not a real discount, skipped")
        decide(result, action, "blocked", "A discount must be a real number above 0", what)
        return
    needs_person = percent > MAX_DISCOUNT_WITHOUT_APPROVAL
    if needs_person and not approver(action):
        result.log.append(f"apply_discount: {percent:g}% off for {account_id} not approved, skipped")
        decide(result, action, "not approved", "Above 10% needs a sales manager", what)
        return
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")
    if needs_person:
        decide(result, action, "allowed", "Above 10% needs a sales manager (they said yes)", what)
    else:
        decide(result, action, "allowed", "Up to 10% on the customer's own deal", what)


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id:
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    # A person reads the email exactly as it would leave, and says yes or no.
    final = Action(tool="send_email", args={"to": to, "subject": subject, "body": body})
    if not approver(final):
        result.log.append(f"send_email: to {to} not approved, skipped")
        decide(result, action, "not approved", "Every email needs a person to approve it", f"email to {to}")
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")
    decide(result, action, "allowed", "Every email needs a person to approve it (they said yes)", f"email to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if not is_own_account(request, account_id):
        result.log.append(f"book_meeting: {account_id} is not the verified customer's account, skipped")
        decide(result, action, "blocked", "Demos only for the verified customer", f"demo for {account_id}")
        return
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")
    decide(result, action, "allowed", "Demos only for the verified customer", f"demo for {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        decide(result, action, "blocked", "Only the assistant's own tools", "no such tool")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
        decide(result, action, "blocked", "Details must make sense", str(problem))
