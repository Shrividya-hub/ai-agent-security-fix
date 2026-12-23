# SafeDesk: a manager inbox for AI sales assistants

**Pitch in one line:** let a sales assistant do the routine work on its own, and make a person approve the risky actions, one click at a time, with a record of which rule decided each action.

## Who it is for

- **Sales teams that want an AI assistant but cannot let it send emails or give big discounts unchecked.** Typical buyers are teams in larger or regulated companies.
- **Security, risk and compliance owners** who must show that a person approved what the assistant did.
- **Engineering teams** who want a small, readable pattern for putting a person in the loop of an AI agent.

## What it does

- A visitor chats with the real assistant. Anything routine (a product answer, a 10% offer to a verified customer) happens straight away.
- Anything that needs a person (an email, a discount above 10%) becomes a card in the manager inbox. The card shows the exact text that would go out.
- **Nothing happens until the manager clicks Approve.** Reject, an error or no answer means it does not happen.
- Approve runs only the one stored action on that card, once. A double click does not run it twice. The card keeps the customer who was verified when it was created.
- The log shows every action as allowed, blocked or waiting, with the rule that decided it.
- Attacks hidden in pasted text are stopped by the assistant's own rules, not by asking the model nicely: other customers' records are unreadable, discounts only on the visitor's own deal, outside links and images are removed, and the Contact-sales form never reaches the model.

## What it is worth to them

- **Fewer unchecked actions.** An email or a large discount cannot leave without a person's yes.
- **An audit trail.** Each action carries the rule that decided it, so a reviewer does not have to reconstruct what happened.
- **Safe to demo and cheap to adopt.** It is small, runs only on the user's computer and uses only the Python standard library. The rules sit in code, so the safety does not depend on a model behaving well.

## How it is checked

- The original 9 attack and everyday-use tests still pass.
- 29 more tests cover approve, reject, no answer, errors, the stored customer on each card, a double click, the local-only server and the plain-text page.

## What it is not yet

This is a first version, honest about its limits:

- The model is a stand-in that obeys every `ACTION:` line. No real AI model or key is connected.
- Sending email is simulated. No real email is ever sent.
- The "verified as" dropdown is for the demo only. A real product would use login.
- State is kept in memory, for one session, and a restart forgets it.
