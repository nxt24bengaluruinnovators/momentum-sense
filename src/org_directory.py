"""The login roster: reference/rules/org_directory.json, one demo person per org role (the 3 cost-approver
tiers plus the 6 sign-off parties - see that file's meta.note). Two things read this roster:

  scripts/deploy_inbox.py    creates one Cognito demo user per row, custom:role = row["role"]
  State.seed_directory       writes the same rows into DynamoDB (pk DIRECTORY, sk username) / state.json,
                              a read-only reference directory for the inbox UI (who can sign what)

`username` is derived here, not stored in the JSON, so renaming a person never changes their login id.

  .venv/bin/python src/org_directory.py            # print the roster with derived usernames
  .venv/bin/python src/org_directory.py --seed      # write it into State() (DynamoDB if MS_TABLE is set)
"""
from pathlib import Path
import re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import cost_roles, load  # noqa: E402
from signoffs import signer_roles  # noqa: E402


def role_slug(role):
    """A Cognito username may only contain letters, digits and _ - . @ ; 'FP&A' etc. need the '&' stripped."""
    slug = re.sub(r"[^a-z0-9.\-_@]", "", role.lower().replace(" ", "-"))
    return re.sub(r"-+", "-", slug).strip("-")


def username(row):
    return f"{role_slug(row['role'])}.{row['person'].lower()}"


def roster():
    """Each org_directory.json row, with its derived username. Raises if a row's role is not one
    approval.py or signoffs.py will actually accept - a typo here would silently lock a demo account
    out of the one thing it exists to sign."""
    known = set(cost_roles()) | set(signer_roles())
    rows = load("reference/rules/org_directory.json")
    for row in rows:
        if row["role"] not in known:
            raise ValueError(f"org_directory.json has role {row['role']!r}, not a current cost-approver or sign-off role")
        row["username"] = username(row)
    return rows


def main():
    import json
    rows = roster()
    if "--seed" in sys.argv:
        from state import State
        state = State()
        added = state.seed_directory(rows)
        print(f"seeded {added} new directory entr{'y' if added == 1 else 'ies'} ({len(rows)} total in the roster)")
        return
    print(json.dumps(rows, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
