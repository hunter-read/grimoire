"""``||Secrets||`` with several GMs: who reads each, and saving round the rest."""
import random

import pytest

from backend.text.gm_secrets import CampaignSecrets, SecretsUnplaced, is_for_all_gms, secret_spans

# Ana owns the campaign, Ben is its other GM and Pia plays in it.
SECRETS = CampaignSecrets("ana", frozenset({"ana", "ben"}))


def _write(body, user, stored="", secrets=SECRETS):
    return secrets.write(stored, body, user)


class TestWhoReadsWhat:
    def test_a_plain_secret_is_its_writers_alone(self):
        stored = _write("The duke ||is a vampire|| smiles.", "ben")
        assert SECRETS.read(stored, "ben") == "The duke ||is a vampire|| smiles."
        assert SECRETS.read(stored, "ana") == "The duke  smiles."
        assert SECRETS.read(stored, "pia") == "The duke  smiles."

    @pytest.mark.parametrize("tag", ["@gms", "@GMs", "@gms:", " @gms", "\n@gms"])
    def test_one_marked_for_the_gms_is_every_gms(self, tag):
        stored = _write(f"A ||{tag} trapdoor|| here.", "ben")
        for gm in ("ana", "ben"):
            assert SECRETS.read(stored, gm) == f"A ||{tag} trapdoor|| here."
        assert SECRETS.read(stored, "pia") == "A  here."

    def test_a_word_that_only_starts_like_the_mark_is_not_it(self):
        assert not is_for_all_gms("||@gmscreen notes||")
        assert SECRETS.read(_write("||@gmscreen notes||", "ben"), "ana") == ""

    def test_nobody_is_told_whose_a_secret_is(self):
        stored = _write("||mine|| ||@gms ours||", "ben")
        for reader in ("ana", "ben", "pia"):
            assert "@u:" not in SECRETS.read(stored, reader)

    def test_a_secret_from_before_there_were_others_is_the_owners(self):
        assert SECRETS.read("||old||", "ana") == "||old||"
        assert SECRETS.read("||old||", "ben") == ""

    def test_it_stays_theirs_when_the_campaign_is_handed_on(self):
        handed_on = CampaignSecrets("ben", frozenset({"ana", "ben"}), "ana")
        assert handed_on.read("||old||", "ana") == "||old||"
        assert handed_on.read("||old||", "ben") == ""

    def test_a_secret_of_somebody_no_longer_a_gm_is_the_owners(self):
        stored = _write("||mine||", "ben")
        after = CampaignSecrets("ana", frozenset({"ana"}))
        assert after.read(stored, "ana") == "||mine||"
        assert after.read(stored, "ben") == ""

    def test_a_typed_name_does_not_make_it_somebody_elses(self):
        typed = "||@u:ana forged||"
        stored = _write(typed, "ben")
        assert SECRETS.read(stored, "ana") == ""
        assert SECRETS.read(stored, "ben") == typed
        assert SECRETS.read(_write(typed, "ana"), "ana") == typed

    def test_a_players_pipes_stay_text(self):
        stored = _write("||@gms not a secret||", "pia")
        assert secret_spans(stored) == []
        assert SECRETS.read(stored, "ana") == stored


class TestSavingRoundOthers:
    def test_a_gm_keeps_the_secret_they_cannot_see(self):
        stored = _write("One. ||ben's|| Two.", "ben")
        seen = SECRETS.read(stored, "ana")
        saved = _write(seen.replace("Two", "Three") + " ||ana's||", "ana", stored)
        assert SECRETS.read(saved, "ben") == "One. ||ben's|| Three. "
        assert SECRETS.read(saved, "ana") == "One.  Three. ||ana's||"

    def test_a_player_keeps_them_all(self):
        stored = _write("One. ||ben's|| Two. ||@gms both||", "ben")
        saved = _write("One. Two! ", "pia", stored)
        assert "||ben's||" in SECRETS.read(saved, "ben")
        assert "||@gms both||" in SECRETS.read(saved, "ana")
        assert SECRETS.read(saved, "pia").replace(" ", "") == "One.Two!"

    def test_any_gm_may_drop_one_for_all_of_them(self):
        stored = _write("One. ||@gms both||", "ben")
        assert _write("One.", "ana", stored) == "One."

    def test_an_edit_that_would_bare_one_is_refused(self):
        # The new fence would hold the opening marker and the diagram's own.
        diagram = "```mermaid\nerDiagram\n  STEWARD ||--o{ TRAITOR : hides\n```"
        stored = _write(f"Intro\n||\n{diagram}\n||\nOutro\n", "ben")
        seen = SECRETS.read(stored, "ana")
        with pytest.raises(SecretsUnplaced):
            _write("```\n" + seen, "ana", stored)

    def test_saves_in_any_order_lose_and_leak_nothing(self):
        """Whoever saves, each secret is there for its readers and no one else."""
        rng = random.Random(960)
        words = ["ash", "bell", "\n\n", "crow", "||", "\\", "`code`", "|"]
        for _ in range(400):
            body, own = "Start.", {"ana": set(), "ben": set()}
            for turn in range(6):
                who = rng.choice(["ana", "ben", "pia"])
                seen = SECRETS.read(body, who)
                at = rng.randrange(len(seen) + 1)
                # Not inside a secret of theirs, which would change that one.
                if any(s < at < e for s, e in secret_spans(seen)):
                    at = len(seen)
                add = f" {rng.choice(words[:4])} "
                if who != "pia" and rng.random() < 0.6:
                    add = f" ||{who}{turn}|| "
                try:
                    body = _write(seen[:at] + add + seen[at:], who, body)
                except SecretsUnplaced:
                    continue
                if "||" in add:
                    own[who].add(add.strip())
                for reader in ("ana", "ben", "pia"):
                    text = SECRETS.read(body, reader)
                    got = sorted(text[s:e] for s, e in secret_spans(text))
                    assert got == sorted(own.get(reader, ())), (reader, body)
                    for other in {"ana", "ben"} - {reader}:
                        assert f"||{other}" not in text, (reader, body)
