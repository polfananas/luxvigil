"""Invite rings: one account that invites a pile of accounts that look off.

Plenty of AI platforms give credits for inviting people, to the inviter, to
the new account or both (New API and One API do, see QuotaForInviter and
QuotaForInvitee). A farm then doesn't need anything else: one "mother" account
invites dozens of throwaway accounts, each one spends its welcome credit, and
the mother collects a reward per invite.

Inviting a lot of people isn't suspicious on its own. Someone with an audience,
a teacher with a class, a team lead onboarding a team all do it. So the same
rule as a shared network in farms.py: the invites only count when the invited
accounts have something else off (a throwaway email, the prompts of a
copy-paste bot).

  - an inviter with min_accounts+ invited accounts in the logs, and at least
    one of them off, shows up
  - at least half of them off: likely abuse, and everything those accounts
    did is the signal. They exist to drain credits, so there's no "rest"
  - fewer than half: worth a look
  - what the inviter itself spent is always worth a look, its rewards may be
    what it's spending

This needs to know who invited whom, which request logs usually don't have.
New API keeps it in the users table (inviter_id): see --users. A plain CSV can
bring it in an `inviter` column.

What it won't catch: invited accounts with normal-looking emails and their
own prompts. Nothing else is off, so the invites alone say nothing.
"""

from dataclasses import dataclass, field


@dataclass
class InviteRing:
    inviter: str
    accounts: list[str]  # the invited accounts seen in the logs
    corroborated: int  # of those, how many have something else off
    requests: int = 0  # everything the invited accounts did
    cost_usd: float = 0.0
    inviter_requests: int = 0  # what the inviter did itself
    inviter_cost_usd: float = 0.0
    first_seen: object = None
    last_seen: object = None
    _accounts: set = field(default_factory=set, repr=False, compare=False)

    def __post_init__(self):
        self._accounts = set(self.accounts)

    @property
    def likely(self):
        return 2 * self.corroborated >= len(self.accounts)

    def is_signal(self, r):
        """For a likely ring, every request of the invited accounts is the signal."""
        return self.likely and r.account_id in self._accounts

    @property
    def why(self):
        n = len(self.accounts)
        who = "all" if self.corroborated == n else f"{self.corroborated}"
        return f"{self.inviter} invited {n:,} accounts, {who} with throwaway emails or bot prompts"


def find_invite_rings(requests, suspects, min_accounts=5):
    """Return the invite rings in `requests`: likely ones first, then biggest cost first.

    `suspects`: accounts that look off on their own (see suspect_accounts in farms.py).
    """
    inviter_of = {}
    for r in requests:
        if r.inviter and r.inviter != r.account_id and r.account_id not in inviter_of:
            inviter_of[r.account_id] = r.inviter

    invited = {}
    for account, inviter in inviter_of.items():
        invited.setdefault(inviter, set()).add(account)

    rings = {}
    for inviter, accounts in invited.items():
        off = len(accounts & suspects)
        if len(accounts) >= min_accounts and off:
            rings[inviter] = InviteRing(inviter=inviter, accounts=sorted(accounts), corroborated=off)
    if not rings:
        return []

    ring_of = {a: ring for ring in rings.values() for a in ring.accounts}
    for r in requests:
        ring = ring_of.get(r.account_id)
        if ring:
            ring.requests += 1
            ring.cost_usd += r.cost_usd
            ring.first_seen = r.timestamp if ring.first_seen is None else min(ring.first_seen, r.timestamp)
            ring.last_seen = r.timestamp if ring.last_seen is None else max(ring.last_seen, r.timestamp)
        own = rings.get(r.account_id)
        if own:
            own.inviter_requests += 1
            own.inviter_cost_usd += r.cost_usd

    return sorted(rings.values(), key=lambda g: (not g.likely, -g.cost_usd, g.inviter))
