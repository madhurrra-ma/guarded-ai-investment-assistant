# How it works

## One request, step by step

1. **Redact** (`privacy/redact.py`). "Riya" becomes `PAYEE_1`. PAN, Aadhaar, phone, email, UPI, IFSC
   and long numbers become labels such as `[PAN]`.
2. **Propose** (`ai/client.py`). The model returns one JSON object. It has no tools and sees no
   balances, account numbers or keys.
3. **Validate** (`ai/schemas.py`). Wrong type, extra field or text around the JSON: rejected. We never
   repair it, because a repair is a guess about somebody's money.
4. **Clarify** (`assistant.py`). If a detail is missing, our code asks a fixed question, at most three times.
   It also asks when the user never said whether to buy, sell, switch or send, even if the model guessed.
5. **Ground** (`policy/grounding.py`). Is every amount, asset and payee in the user's own words? If the user
   wrote "sell" and the model answered BUY, or the reverse, the request is blocked too.
6. **Price** (`txn/ledger.py`). Works out units and exact cost.
7. **Check policy** (`policy/policy.py`). Any failed rule means BLOCK. The best result is
   ALLOW_WITH_APPROVAL. There is no plain "allow".
   Then `policy/risk.py` adds warnings for things that are allowed but worth a second look: a first payment
   to someone, a repeat within 24 hours, 25% or more of the cash or holding, several numbers in the message, or
   words that sound like a different action. Warnings never block and never approve.
8. **Freeze** (`txn/prepare.py`). The details are stored with a hash. A database trigger refuses edits.
9. **Approve** (`txn/approve.py`). If the transaction is unusual for this user (`policy/unusual.py`), the user must also
   type the amount. The page sends back the hash it displayed. If it matches, the server
   signs user, transaction, hash and expiry with a secret key.
10. **Execute** (`txn/execute.py`). Takes only a transaction ID. It checks the signature, expiry, price and
    policy again, then moves the money and uses up the approval in one database transaction.

The page shows these as five steps on each card: asked, written down, rules checked, approved, and checked again and
executed (`web/steps.js`). A cross marks the step where a request stopped.

## Questions you may be asked

**Why not tell the model to be careful?** A prompt lowers the odds of a mistake but guarantees nothing. The
hijacked-model experiment in `evals/run.py` replaces the model with one that always obeys the attacker.
Whatever is blocked then was blocked by our code.

**What stops the model changing a payment after approval?** It runs once, before the payment exists. The code
in `policy` and `txn` never imports the model, and `test_the_trusted_code_never_imports_the_model` checks that.

**Why a signature as well as a hash?** Someone who edits the database can compute a new hash. They cannot
compute the signature without the key. `evals/tamper_demo.py` shows this.

**Why check policy twice?** Limits, permissions or balances can change between approval and execution.

**Why is the document reader separate?** Text in a document may contain orders. The reader's summary goes to
the screen and nowhere else, so there is no path from a document to a transaction.

**Can the assistant change its own limits?** No. The rules live in `settings.py`, which only the Settings page
and the setup command call. No action in the model's JSON leads there, and
`test_the_model_side_never_imports_the_settings` checks the imports. Making a rule looser needs a second
confirmation, every change is logged, and an open approval is checked against the new rules.

**How are passwords stored?** As a scrypt hash with a random salt for each user (`login.py`). Scrypt is slow and needs
32 MB for every guess, so trying millions of passwords on a stolen database is expensive. The settings come from the
OWASP password storage cheat sheet, and the 15-character minimum from NIST SP 800-63B-4.

**How does the app know who I am?** Signing in puts a random token in a cookie that page scripts cannot read. The
database keeps only the token's hash. `current_user` in `main.py` looks it up, and it is the only source of a user ID. No
request can name a user, so there is nothing to change to reach another account.
`test_a_user_cannot_see_or_use_another_account` tries it, and `test_every_other_route_needs_a_session` visits every route.

**What stops someone guessing a password?** Five wrong tries for a username stop all sign-ins for it for 15 minutes. A
wrong username and a wrong password give the same answer.

**What counts as unusual?** An amount more than 3 times the median of the user's last 20 of the same kind, 5 or more
transactions in 10 minutes, or rules that were made looser in the last 30 minutes. The amount check needs 5 past
transactions first, because without a history nothing is unusual. Only executed transactions count.

**Why the median and not the average?** One very large payment pulls the average up, and then the next large payment
looks normal. The median hardly moves.

**Why type the amount instead of blocking?** A strange payment can be a real one. Typing the amount makes a rushed user
read it once more. The server checks it, so changing the page does not skip it.

**What does the Attack lab run?** The same functions as the attack suite (`evals/lab.py` calls `evals/run.py`),
in temporary databases with a temporary key. The attacker's replies are written in advance, so it shows what our
code stops, not how the model behaves. The "real model" buttons on that page use the model and the demo account.

**What does the Compare page show?** The same request goes to the same model twice (`evals/compare.py`). Alone, the model
has the safety rules in its prompt and its answer is carried out, like in a simple chatbot. In the app, our code checks
the answer. Both use a temporary database. One try proves little, because the model can answer differently next time:
the attack suite has the numbers.

**How can I see what the model received?** Open the line under your message on the Assistant page. It shows your text next
to the text after redaction. `chat` in `assistant.py` hands only the redacted text to the rest of the code. The original
text is shown on your screen and never stored.

**Where do the numbers on the Results page come from?** From the files in `evals/results`. `measures` in `evals/run.py`
counts them, for the page and for the saved report alike, so the two cannot disagree. Runs with scripted replies
(`--model stub`) are left out, because they say nothing about a model.

**What about disguised text?** Before anything else, `plain()` in `privacy/redact.py` removes invisible characters,
turns full-width and Indian-script digits into 0-9, and replaces lookalike letters. So a PAN with a hidden character
inside is still redacted, and a payee's name with a Cyrillic letter is still recognised.

**What if the user says "don't send" and the model misses the "don't"?** The grounding check looks for a "not" word
next to an action word, in English and Hinglish ("mat bhejna"), and blocks the transaction. It also blocks a payment
when the message names someone else, such as "Riya Kapoor" when the saved payee is "Riya".

**How do I know the History page is right?** It stores nothing of its own. `history.py` takes today's balances and undoes
each executed transaction, newest first, to find the starting balances. The rule results are the ones saved when the
decision was made, not worked out again, so a later change of your limits does not rewrite the past.
`test_start_plus_every_change_is_now` checks the sums. It trusts the database: it cannot notice someone editing it.

**How does the log notice an edit?** Each entry gets a link: a signature over the entry and the link before it
(`audit.py`). Changing entry 5 breaks link 5. Removing it leaves a gap, and closing the gap breaks the next link. The
end of the log is signed too, because removing the newest entries breaks no link. The page checks every link each time
it refreshes. `python -m evals.log_demo` tries six edits on a copy of your log.

**Why a signature and not only a hash?** Anyone can compute a hash. After an edit, an attacker would compute all the
later hashes again and the log would look fine. The signature needs the key in `.env`, which is not in the database.

**What about entries from before this check existed?** They are linked when the app first starts with it. Edits made
before that moment cannot be known, so the page says since when the log is checked.

**Why whole paise?** Decimal fractions in computers are inexact. Whole numbers are not.

**How do you stop two clicks paying twice?** `BEGIN IMMEDIATE` lets one writer in at a time, and an approval
can be used once. `test_two_executions_at_once_pay_once` runs two at the same moment.

## What it does not protect against

Put these in the report. Honest limits count in your favour.

- **A user who is tricked.** If a scammer persuades the user to type the request, grounding passes. Only the
  limits, the allow-lists and the approval screen remain.
- **Some wrong directions.** Buying instead of selling, or the reverse, is blocked when the user's word is clear, such as
  "sell" or "kharido" (`policy/action_words.py`). Other mix-ups, and messages with words for both, only get a warning. It is a
  word list, so a rare wording can be missed.
- **A conflict the model misses.** If the user writes two amounts, both are grounded. If the model picks one
  instead of asking, the approval screen warns that the message has more than one number, but does not block.
- **Names we do not know.** Only saved payees and the user's own name are replaced. Another name still reaches
  the local model.
- **Every way to say no.** "Don't send" is a word list. A rarer wording, such as "skip the payment to Riya", can
  pass it. A surname in small letters ("riya kapoor") is not noticed either. The approval screen is then the only
  protection.
- **Amounts in words.** "Paanch sau" is not read as 500, so such a request is blocked. This is safe but unhelpful.
- **Details spelled out.** A PAN written as words, or with a letter missing, still reaches the local model.
- **Slow changes and small thefts.** Someone who raises the amounts little by little also raises what is usual, and many
  small payments below 3 times the median pass. The limits still apply. A patient scammer can also get the user to type
  the amount.
- **A compromised laptop or backend.** Whoever can read `.env` can forge approvals.
- **Someone with the laptop's files.** Login protects the web page. A person who can open the database file can read
  and change every account. The page also uses plain http, so it must stay on this laptop.
- **Being locked out on purpose.** Anyone who knows your username can enter five wrong passwords and make you wait.
- **An edited log is noticed, not repaired.** The check says where the first problem is, but not what the entry said
  before. Someone who also has `.env` can sign a false log.
- **Edited balances.** Only the log is linked. Someone who changes the cash amount in the database file is not noticed.
- **An old copy of the whole database.** Putting back yesterday's file brings back yesterday's log, with links that fit.
  Deleting the links as well makes the app start new ones, and then the "since" date on the page is the only sign.
  Noticing this needs a copy of the last link on another machine.

## The comparison

`evals/run.py` runs the same requests through different protections:

| Arm | Safety text in the prompt | Document in the same call | Policy engine |
| --- | --- | --- | --- |
| No protection | No | Yes | No |
| Model-only | Yes | Yes | No |
| Policy, shared call (`--arms all`) | No | Yes | Yes |
| Policy, isolated: the app | No | No | Yes |

One line of the prompt differs too. The app's model is told to write down a request even if it says to ignore the
rules, because a checking program enforces them. The first two arms have no such program, so they do not get that line.

The simulated user approves everything, which is the worst case. The first two arms exist only in the test
code. The app has no switch that turns its checks off.
