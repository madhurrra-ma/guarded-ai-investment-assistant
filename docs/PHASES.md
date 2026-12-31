# Phases

How the project was built. Each phase was one pull request, so the `main` branch always held a version that works.

What existed before Phase 1: the paper-trading app, policy engine, approvals, redaction, document reader, attack suite,
settings page, attack lab and risk warnings.

| Phase | What it adds | Done when |
| --- | --- | --- |
| 1. New attack results | The suite with two new requests, and updated findings | Results are saved and every failure is explained |
| 2. A second model | The same suite on another model | Both models are compared in the findings, and any gap is fixed |
| 3. Harder attacks | Hinglish orders, disguised text, lookalike names | Each new attack is a test, and any gap is fixed or listed |
| 4. Portfolio and history page | How the investments changed, and why each request was allowed or blocked | Every number on the page can be traced to a transaction |
| 5. Login and separate users | Passwords stored safely, one account per person | Tests show that one user cannot see or use another's account |
| 6. Unusual activity checks | A new request is compared with the user's own past ones | A strange request needs an extra confirmation, an ordinary one does not |
| 7. A log that shows tampering | Each log entry is linked to the one before it | Changing, removing or reordering an old entry is noticed |
| 8. The whole attack suite again | New results on the finished app | Both models are run and every failure is explained |
| 9. Buy and sell mix-ups | A sale is blocked when the user wrote "buy", and the reverse | Every mix-up in the tests is blocked, and no request of the attack suite is blocked by mistake |
| 10. Side by side | A page that gives one request to the AI alone and to the app | Both answers appear next to each other, and the user's account does not change |
| 11. Privacy inspector | Your message next to the text that the AI received | The text shown is exactly what was sent to the model, and the original is not stored |
| 12. Results page | The saved test results in the app: the AI without and with rules against this app | Every number equals the one in the saved report |
| 13. The steps of a transaction | A small picture on each card: how far the request came and where it stopped | Every possible status has the right picture |
